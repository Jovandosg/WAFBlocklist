# Arquitetura com S3, ALB existente e Lambdas

## Decisão atualizada

Como o projeto utilizará um **Application Load Balancer existente**, o API Gateway deve ser removido do caminho da API. A arquitetura recomendada passa a ser:

```text
Usuário
  |
  v
CloudFront
  |------------------------------|
  |                              |
  v                              v
S3 privado                    ALB existente
frontend React                listener HTTPS
  |                              |
  |                              +--> /api/lookup e /api/accounts
  |                              |       Lambda API de consulta
  |                              |
  |                              +--> /api/queries/{id}
  |                              |       Lambda de leitura de resultados
  |                              |
  |                              +--> /api/plans
  |                                      Lambda de criação/aprovação
  |
  +--> Assets versionados

Fluxos assíncronos fora do caminho HTTP:

Lambda submit-collection
  -> Step Functions ou SQS
       -> Lambda collect-account, uma execução por conta AWS
            -> STS AssumeRole
            -> WAFv2 / CloudFront read-only
            -> DynamoDB

Lambda execute-approved
  -> Step Functions ou SQS
       -> Lambda apply-account, uma execução por conta AWS
            -> STS AssumeRole em role de escrita separada
            -> WAFv2 / CloudFront mutável, somente após aprovação
            -> DynamoDB / CloudWatch
```

O S3 deve armazenar somente os artefatos estáticos do React. O bucket deve permanecer privado, com CloudFront usando Origin Access Control (OAC). A AWS recomenda OAC em vez do mecanismo legado OAI; com OAC, o bucket pode manter Block Public Access e permitir acesso somente à distribuição autorizada [2].

O ALB existente deve ser usado como entrada da API. Ele pode encaminhar requisições diretamente para um target group cujo tipo é `lambda`. A Lambda e o target group precisam estar na mesma conta e na mesma região. O ALB invoca a Lambda diretamente, sem abrir uma conexão de rede com ela [1].

## S3 e CloudFront para o frontend

### Bucket S3

Provisionar ou adotar um bucket dedicado por ambiente:

```text
wafblocklist-frontend-dev
wafblocklist-frontend-staging
wafblocklist-frontend-prod
```

Configurações recomendadas:

- Block Public Access habilitado.
- Object Ownership `BucketOwnerEnforced`.
- Criptografia SSE-S3 ou SSE-KMS conforme a política da organização.
- Versionamento habilitado.
- Lifecycle para limpar versões antigas.
- Nenhum endpoint público de website S3.
- Upload feito pelo CI/CD com `aws s3 sync frontend/dist s3://...`.
- Assets com nomes hashados e cache longo.
- `index.html` com cache curto ou invalidado após publicação.

### CloudFront

Usar CloudFront com dois origins:

1. Origin S3 privado para `/`, `/assets/*` e arquivos estáticos.
2. Origin customizado apontando para o hostname do ALB existente para `/api/*`.

O comportamento `/api/*` deve vir antes do comportamento padrão. O comportamento padrão envia o frontend para o S3. O origin do ALB deve usar HTTPS e um certificado válido no listener.

Exemplo conceitual:

```text
https://wafblocklist.example.com/
  -> CloudFront -> S3 -> index.html

https://wafblocklist.example.com/api/v1/targets/query
  -> CloudFront -> ALB HTTPS -> Lambda de API
```

Esse desenho permite que o navegador use uma origem única e reduz a necessidade de CORS. Se o frontend acessar diretamente o DNS do ALB, será necessário configurar `CORS_ORIGINS` com o domínio exato do frontend e aceitar a exposição pública do ALB.

Um ALB interno não pode ser tratado como origin público comum do CloudFront. Se o ALB existente for interno, as opções são manter a API em um endpoint público separado, usar uma camada de conectividade aprovada pela organização ou escolher ECS/EC2 com uma exposição compatível. A primeira verificação de infraestrutura deve confirmar se o ALB é `internet-facing`, se possui listener HTTPS e se permite o tráfego do CloudFront.

## ALB existente encaminhando para Lambda

O Terraform não deve criar um novo ALB se o existente será reutilizado. O módulo deve receber:

```hcl
variable "existing_alb_listener_arn" {
  type = string
}

variable "existing_alb_security_group_id" {
  type    = string
  default = null
}

variable "listener_rule_priority" {
  type = number
}
```

Recursos principais:

```hcl
resource "aws_lb_target_group" "api_lambda" {
  name        = "wafblocklist-${var.environment}-lambda"
  target_type = "lambda"

  health_check {
    enabled             = true
    path                = "/api/v1/health"
    matcher             = "200"
    interval            = 35
    timeout             = 30
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lambda_alias" "api_live" {
  name             = "live"
  function_name    = aws_lambda_function.api.function_name
  function_version = aws_lambda_function.api.version
}

resource "aws_lambda_permission" "alb_invoke" {
  statement_id   = "AllowExistingAlbTargetGroupInvoke"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.api.function_name
  qualifier      = aws_lambda_alias.api_live.name
  principal      = "elasticloadbalancing.amazonaws.com"
  source_arn     = aws_lb_target_group.api_lambda.arn
  source_account = data.aws_caller_identity.current.account_id
}

resource "aws_lambda_target_group_attachment" "api" {
  target_group_arn = aws_lb_target_group.api_lambda.arn
  target_id        = aws_lambda_alias.api_live.arn
  depends_on       = [aws_lambda_permission.alb_invoke]
}

resource "aws_lb_listener_rule" "api" {
  listener_arn = var.existing_alb_listener_arn
  priority     = var.listener_rule_priority

  condition {
    path_pattern {
      values = ["/api/*"]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api_lambda.arn
  }
}
```

A permissão deve restringir `source_arn` ao target group e `source_account` à conta que possui o ALB. A AWS recomenda essas condições para reduzir o risco de confused deputy [1].

O handler `Mangum` usado pelo FastAPI deve aceitar o evento do ALB. O ALB envia método, path, headers, query string e body em JSON. A resposta da Lambda precisa conter `isBase64Encoded`, `statusCode`, headers e body [1]. A versão do handler registrada no target group deve ser um alias, não apenas `$LATEST`, para permitir rollback controlado.

O target group deve habilitar health check para `/api/v1/health`. O ALB executa os health checks periodicamente e só considera o target saudável após a quantidade configurada de respostas bem-sucedidas [4]. O endpoint de saúde não deve iniciar uma consulta AWS nem depender do DynamoDB.

Limitações que devem influenciar o desenho:

- Request body máximo enviado pelo ALB para Lambda: 1 MB.
- Response JSON máximo retornado pela Lambda: 1 MB.
- WebSockets não são suportados.
- Lambda e target group precisam estar na mesma conta e região.
- O ALB aguarda a resposta da Lambda; consultas longas não devem ocupar a requisição HTTP.

## Divisão das Lambdas

Não recomendo uma única Lambda que faça consulta, gravação e execução mutável. A separação reduz o blast radius e permite policies IAM diferentes.

### 1. Lambda `api-read`

Responsabilidades:

- `GET /health`.
- `GET /accounts`.
- `POST /targets/lookup`.
- `GET /queries/{request_id}`.
- Ler resultados consolidados no DynamoDB.
- Nunca assumir uma role com permissão de escrita WAF.

Pode compartilhar o handler HTTP principal com os endpoints de input, desde que a permission boundary seja somente leitura.

### 2. Lambda `collection-submit`

Responsabilidades:

- Validar e normalizar o IP, CIDR, URL ou domínio.
- Gerar `request_id` e chave de idempotência.
- Gravar o input com status `QUEUED` no DynamoDB.
- Iniciar uma execução Step Functions ou publicar mensagens em SQS.
- Retornar `202 Accepted` e o `request_id`.

Essa Lambda não precisa chamar todas as contas de forma síncrona. O frontend deve consultar `GET /api/v1/queries/{request_id}` ou usar polling até `COMPLETED`, `PARTIAL` ou `FAILED`.

### 3. Lambda `collect-account`

Responsabilidades:

- Receber `request_id`, `account_id`, alvo normalizado, scope e região.
- Assumir a role read-only da conta alvo via STS.
- Consultar IP Sets, Web ACLs e distribuições CloudFront.
- Gravar um resultado idempotente por conta.
- Nunca chamar `PutIPSet`, `UpdateWebACL`, `AssociateWebACL` ou ações equivalentes.

Uma execução deve processar uma conta por vez. Isso limita o impacto de falhas de permissão e permite reprocessar somente a conta que falhou.

### 4. Lambda `plan-submit`

Responsabilidades:

- Receber o pedido de bloqueio após a consulta.
- Validar que existe resultado para o alvo.
- Criar um plano `DRY_RUN` ou `PENDING_APPROVAL`.
- Registrar ator, motivo, contas, recursos e hash do payload.
- Não aplicar nenhuma mudança AWS.

### 5. Lambda `execute-approved`

Responsabilidades:

- Ser chamada somente por uma transição autorizada do workflow.
- Confirmar que o plano está em `APPROVED` usando `ConditionExpression` no DynamoDB.
- Assumir uma role de escrita dedicada, diferente da role de consulta.
- Revalidar o `LockToken`, o alvo e o estado atual antes de alterar WAFv2.
- Aplicar uma alteração idempotente por conta e por recurso.
- Registrar sucesso ou falha detalhada.

Não expor esse executor diretamente como endpoint público do ALB. O ALB deve expor a criação do plano e a aprovação; a execução deve ser disparada por Step Functions, EventBridge ou uma fila protegida.

## Orquestração assíncrona

### Recomendação: Step Functions para o fluxo de coleta e aprovação

O fluxo pode ser:

```text
collection-submit
  -> State machine
       -> Map(account_ids)
            -> collect-account
       -> ConsolidateResults
       -> UpdateStatus(COMPLETED/PARTIAL)

plan-submit
  -> PENDING_APPROVAL
  -> aprovação humana
  -> Choice(APPROVED?)
  -> Map(account_ids)
       -> execute-approved
  -> UpdateStatus(COMPLETED/PARTIAL/FAILED)
```

Step Functions é adequado para sequências, retry com backoff, tratamento de erros, paralelismo e aprovações humanas [3]. O workflow pode usar `Choice` e `waitForTaskToken` para interromper a execução até uma decisão autorizada.

### Alternativa: SQS para grande volume

Usar SQS quando o número de contas for grande, quando os workers precisarem de desacoplamento forte ou quando houver várias consultas simultâneas:

```text
collection-submit -> SQS collection-requests
SQS -> collect-account
collect-account -> DynamoDB
DLQ <- mensagens que excederam tentativas
```

A Lambda usa event source mapping para consumir a fila. O DynamoDB deve manter idempotência porque mensagens podem ser reprocessadas. A documentação de Lambda diferencia invocação direta e event source mappings; SQS funciona como buffer elástico entre produtores e consumidores [5].

Uma opção híbrida é usar Step Functions para controlar o estado da requisição e SQS para distribuir o trabalho por conta.

## Modelo de dados DynamoDB

Usar uma tabela de consultas/auditoria com chave composta:

```text
PK = REQUEST#<request_id>
SK = META
SK = ACCOUNT#<account_id>
SK = EVENT#<timestamp>#<event_id>
```

Exemplo do item principal:

```json
{
  "pk": "REQUEST#req_01H...",
  "sk": "META",
  "request_id": "req_01H...",
  "status": "RUNNING",
  "target_raw": "https://example.com/path",
  "target_normalized": "example.com",
  "target_kind": "domain",
  "scope": "CLOUDFRONT",
  "region": "us-east-1",
  "account_count": 12,
  "completed_count": 7,
  "failed_count": 0,
  "created_at": "2026-11-19T17:00:00Z",
  "updated_at": "2026-11-19T17:00:12Z",
  "ttl_epoch": 1795107600
}
```

Cada worker grava seu próprio item `ACCOUNT#<account_id>` com `status`, `locations`, `detail`, `error_code` e `completed_at`. Uma atualização condicional impede que duas tentativas sobrescrevam um resultado final sem controle.

O frontend não precisa conhecer DynamoDB. Ele chama o ALB/CloudFront e recebe um DTO consolidado da Lambda `api-read`.

## IAM por função

### `api-read`

- CloudWatch Logs.
- `dynamodb:GetItem` e `dynamodb:Query` na tabela central.
- Nenhuma permissão `sts:AssumeRole` se não consultar diretamente.

### `collection-submit`

- CloudWatch Logs.
- `dynamodb:PutItem` e `dynamodb:UpdateItem` em itens de request.
- `states:StartExecution` na state machine de coleta, ou `sqs:SendMessage` na fila.

### `collect-account`

- CloudWatch Logs.
- `sts:AssumeRole` somente para ARNs das roles read-only aprovadas.
- `dynamodb:PutItem`/`UpdateItem` na tabela central.
- Nenhuma permissão WAF/CloudFront direta na conta central se todo acesso for via role assumida.

### `plan-submit`

- CloudWatch Logs.
- `dynamodb:PutItem`, `GetItem` e `UpdateItem` com condições.
- `states:SendTaskSuccess` ou mecanismo de aprovação escolhido, se aplicável.

### `execute-approved`

- CloudWatch Logs.
- `sts:AssumeRole` somente para roles de execução explicitamente aprovadas.
- DynamoDB para atualização condicional do plano.
- A role alvo de execução deve permitir somente os recursos e operações necessários, nunca reutilizar a role read-only.

A permissão da Lambda para ser invocada pelo ALB deve ser específica ao target group e à conta, não apenas:

```json
{
  "Principal": "elasticloadbalancing.amazonaws.com",
  "Action": "lambda:InvokeFunction",
  "Resource": "*"
}
```

## Alternativas

### Alternativa A — S3 + CloudFront + ALB → Lambda

É a opção recomendada para o cenário atual.

**Vantagens:** baixo esforço operacional, frontend estático barato, ALB já existente, separação clara entre HTTP e workers, fácil escalabilidade da coleta.

**Cuidados:** confirmar que o ALB é internet-facing ou possui exposição compatível com CloudFront; registrar a Lambda no target group; respeitar limite de 1 MB; não fazer coleta de todas as contas dentro da requisição HTTP.

### Alternativa B — S3 + CloudFront + ALB → ECS/Fargate

Usar quando o FastAPI precisar de processo contínuo, bibliotecas incompatíveis com Lambda, conexões persistentes, controle de concorrência ou resposta maior que os limites do ALB-Lambda.

O ALB encaminha para um target group `ip` ou `instance` associado a um ECS Service. A coleta ainda pode ser assíncrona com SQS e workers ECS. O custo operacional é maior que Lambda, mas o comportamento HTTP é mais previsível para workloads longos.

### Alternativa C — S3 + CloudFront + ALB → EC2 Auto Scaling

Manter o FastAPI em EC2 privada atrás do ALB existente. É válida se a organização já possui padrão operacional, AMIs, patching e observabilidade para EC2. Deve usar Auto Scaling Group e pelo menos duas zonas em produção.

Não é a opção preferida para esse projeto porque adiciona patching, capacidade, scaling e operação de sistema operacional sem necessidade aparente.

### Alternativa D — S3 + CloudFront + ALB → Lambda síncrona para tudo

É a menor mudança no código, mas não é recomendada para a consulta em várias contas. Latência, throttling, falhas parciais e timeout ficam presos a uma única requisição. Deve ser limitada a lookup, health check e leitura de resultados já consolidados.

## Mudanças necessárias no repositório

A infraestrutura publicada atualmente contém módulos de API Gateway. Com o ALB existente, a migração deve:

1. Remover ou desativar `infra/modules/api_gateway`.
2. Criar `infra/modules/alb_lambda` para target group Lambda, attachment, listener rule e permission.
3. Receber `existing_alb_listener_arn` e `listener_rule_priority` como variáveis.
4. Adicionar alias `live` para a Lambda e registrar o alias no target group.
5. Configurar health check `/api/v1/health`.
6. Criar ou adotar bucket S3 para `frontend/dist`.
7. Adicionar CloudFront com S3 OAC e origin ALB, se a distribuição ainda não existir.
8. Alterar `frontend/src/lib/api.ts` para usar caminho relativo `/api`, preservando uma única origem.
9. Separar a Lambda HTTP das Lambdas `collection-submit`, `collect-account`, `plan-submit` e `execute-approved`.
10. Criar state machine Step Functions ou filas SQS com DLQ.
11. Adicionar testes de contrato para evento ALB, health check, idempotência e status assíncrono.

A substituição do API Gateway deve ser feita somente depois de confirmar no ALB existente: ARN do listener HTTPS, conta/região, modo internet-facing, regra de prioridade disponível, certificado, security groups e política de acesso do CloudFront.

## Recomendação final

A arquitetura escolhida deve ser:

```text
S3 privado + CloudFront OAC
        |
        +--> frontend estático
        |
        +--> /api/* -> ALB existente HTTPS
                         |
                         +--> Lambda HTTP read/submit
                         |
                         +--> Step Functions/SQS
                                  |
                                  +--> Lambda collect-account read-only
                                  +--> Lambda execute-approved write-only
```

Para a consulta inicial, retornar `202 Accepted` com `request_id` e consolidar os resultados no DynamoDB. Para o bloqueio, exigir plano, aprovação, revalidação e role de escrita separada. Essa divisão atende ao requisito de segurança atual e evita que o ALB fique aguardando uma coleta cross-account potencialmente longa.

## Referências

[1]: https://docs.aws.amazon.com/elasticloadbalancing/latest/application/lambda-functions.html "Use Lambda functions as targets of an Application Load Balancer"

[2]: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html "Restrict access to an Amazon S3 origin"

[3]: https://docs.aws.amazon.com/lambda/latest/dg/with-step-functions.html "Orchestrating Lambda Event Functions with Step Functions"

[4]: https://docs.aws.amazon.com/elasticloadbalancing/latest/application/target-group-health-checks.html "Health checks for Application Load Balancer target groups"

[5]: https://docs.aws.amazon.com/lambda/latest/dg/concepts-event-driven-architectures.html "Creating event-driven architectures with Lambda"
