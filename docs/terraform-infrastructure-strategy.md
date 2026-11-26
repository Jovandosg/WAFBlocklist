# Estratégia de infraestrutura como código com Terraform

## Decisão arquitetural vigente

A decisão vigente substitui o ALB por um **API Gateway REST privado**, integrado diretamente à Lambda FastAPI e protegido por Interface VPC Endpoint. O frontend continua em S3 privado + CloudFront OAC, mas o CloudFront serve somente conteúdo estático; o navegador chama `VITE_API_BASE_URL` a partir de uma rede corporativa com acesso ao endpoint privado. Veja o detalhamento em [`architecture-private-api-gateway.md`](architecture-private-api-gateway.md).

O restante deste documento contém a análise histórica da alternativa ALB e não deve ser usado como instrução de deploy. Para provisionamento atual, use [`infra/README.md`](../infra/README.md).

```text
Usuário corporativo / VPN
  -> Interface VPC Endpoint execute-api
    -> API Gateway REST PRIVATE
      -> Lambda FastAPI/Mangum
           |
           +-> consulta curta read-only
           +-> cria request_id/plan_id
           +-> Step Functions/SQS

CloudFront -> S3 privado/OAC -> React

Step Functions/SQS
  +-> collect-account: STS + WAFv2/CloudFront read-only
  +-> aprovação humana
  +-> execute-approved: STS + role de escrita separada

DynamoDB: inputs, resultados, plano e auditoria
CloudWatch: logs operacionais
CloudTrail: chamadas AWS efetivas
```

A Lambda não roda dentro de uma EC2. EC2 ou ECS/Fargate continuam alternativas válidas quando o FastAPI exigir processo contínuo, conexões persistentes ou workloads que excedam os limites do ALB-Lambda. Para o cenário atual, Lambda é a alternativa de menor operação.

## Componentes Terraform

```text
infra/
├── main.tf
├── lambda.tf
├── workflow.tf
├── workflow_lambdas.tf
├── variables.tf
├── outputs.tf
└── modules/
    ├── lambda/       # API HTTP e alias live
    ├── alb_lambda/   # target group e regra do ALB existente
    ├── frontend/     # S3 privado, OAC e CloudFront
    └── api_gateway/  # legado, não referenciado pela raiz
```

Cada ambiente deve possuir state separado, backend remoto versionado e bloqueado conforme o padrão da organização. Antes de aplicar uma migração, salvar o state atual e revisar o plano completo.

## ALB existente e Lambda

O módulo `alb_lambda` recebe:

- `existing_alb_listener_arn`;
- `alb_listener_rule_priority`;
- nome da função e alias `live`.

Ele cria:

- `aws_lb_target_group` com `target_type = "lambda"`;
- health check `/api/v1/health`;
- `aws_lambda_target_group_attachment`;
- `aws_lambda_permission` com `source_arn` do target group e `source_account`;
- `aws_lb_listener_rule` para `/api/*`.

O listener deve ser HTTPS e o ALB precisa ser acessível pelo CloudFront. A Lambda e o target group devem estar na mesma conta e região. O payload e a resposta da integração têm limite de 1 MB; WebSockets não são suportados. Consultas multi-conta longas retornam `request_id` e seguem de forma assíncrona.

A Lambda usa uma versão publicada e o alias `live`. Isso permite atualizar e reverter a versão sem registrar `$LATEST` no ALB.

## S3 e CloudFront

O módulo `frontend` cria:

- bucket S3 privado;
- Block Public Access;
- `BucketOwnerEnforced`;
- versionamento;
- objetos de `frontend/dist`;
- CloudFront Origin Access Control;
- distribuição com origin S3;
- origin ALB opcional e comportamento `/api/*` sem cache.

O bucket não usa o endpoint público de website S3. A policy permite `s3:GetObject` apenas para o serviço CloudFront e para a distribuição criada. Assets hashados devem ter cache longo; `index.html` deve ter cache curto ou ser invalidado após deploy.

## Lambdas por responsabilidade

A composição provisiona handlers separados:

- `collection_submit`: valida o pedido e inicia o workflow;
- `plan_submit`: cria o plano e grava auditoria;
- `collect_account`: worker por conta, somente leitura;
- `execute_approved`: ponto de execução protegido; o código entregue permanece bloqueado em `dry-run`.

A API HTTP também oferece consulta de resultados, criação de plano, aprovação e leitura da auditoria. Em produção, a identidade deve vir de OIDC/Cognito no ALB, nunca de um campo livre enviado pelo frontend.

## Workflow assíncrono

A tabela DynamoDB usa:

```text
PK = REQUEST#<request_id>
SK = EVENT#<timestamp>#<event_id>
```

O evento armazena ator, e-mail, grupos, IP, user agent, alvo, contas, recurso, status e IDs técnicos. A tabela possui criptografia, Point-in-Time Recovery e TTL para retenção operacional.

SQS e DLQ desacoplam volume de consultas. Step Functions controla paralelismo, retries, falhas parciais e a transição de aprovação. A execução mutável deve exigir estado `APPROVED`, actor diferente do solicitante, idempotência por plano/conta/recurso e revalidação de `LockToken`.

## IAM

### Lambda HTTP e consulta

- CloudWatch Logs;
- DynamoDB `PutItem`, `GetItem` e `Query` somente na tabela de auditoria;
- `organizations:ListAccounts` quando necessário;
- `sts:AssumeRole` somente nas roles read-only autorizadas;
- nenhuma ação mutável de WAF ou CloudFront.

### Worker de execução

A role deve ser separada. Ela pode assumir apenas as roles de escrita previamente aprovadas. O trust policy da role alvo deve exigir `sts:SourceIdentity`, e a sessão deve usar `RoleSessionName` contendo `plan_id` e conta.

As operações efetivas serão evidenciadas por CloudTrail. O DynamoDB registra o contexto humano e o motivo; o CloudTrail registra a API AWS chamada; o CloudWatch registra detalhes operacionais.

## Segurança do ALB e autenticação

O ALB deve usar HTTPS e autenticação OIDC/Cognito ou uma camada corporativa equivalente. O backend deve validar a identidade encaminhada e, em produção, usar `REQUIRE_AUTH=true`. Se a API ficar exposta diretamente fora do CloudFront, o CORS deve ser limitado aos domínios reais.

A regra do ALB deve encaminhar somente `/api/*`. O target group deve responder rapidamente ao health check e não iniciar consultas AWS durante `/api/v1/health`.

## Alternativas mantidas

- **ECS/Fargate atrás do ALB:** escolher se as limitações de Lambda ou o tempo de execução exigirem processo persistente.
- **EC2 Auto Scaling atrás do ALB:** escolher somente se houver padrão operacional de AMI, patching e capacidade já estabelecido.
- **Lambda síncrona para tudo:** não usar para coleta multi-conta; limitar a health, lookup, submit e leitura de resultados.

A comparação detalhada e os limites do ALB-Lambda estão em [`architecture-s3-alb-lambda-options.md`](architecture-s3-alb-lambda-options.md).
