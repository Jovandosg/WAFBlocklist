# Infraestrutura Terraform

Este diretório provisiona a arquitetura recomendada do WAFBlocklist: frontend React em S3 privado com CloudFront OAC, API FastAPI em Lambda atrás de um ALB existente, tabela de auditoria, filas SQS e uma state machine Step Functions para coleta e aprovação.

## Arquitetura

```text
CloudFront
  ├── /*     -> bucket S3 privado + OAC -> React
  └── /api/* -> ALB HTTPS existente
                    -> target group Lambda
                         -> FastAPI + Mangum

DynamoDB audit <- API/planos/workers
SQS + DLQ      <- coleta em escala
Step Functions -> collect_account -> aprovação -> execute_approved
```

O executor de bloqueios continua em `dry-run` por padrão. A role de consulta é read-only; a role de execução mutável deve ser criada e revisada separadamente antes de habilitar qualquer alteração no WAF.

## Organização

- `modules/lambda`: Lambda HTTP, alias `live`, IAM e CloudWatch Logs.
- `modules/alb_lambda`: target group Lambda, permissão restrita, health check e regra `/api/*` do listener existente.
- `modules/frontend`: bucket S3 privado, OAC, distribuição CloudFront e upload de `frontend/dist`.
- `workflow.tf`: DynamoDB de auditoria, SQS/DLQ e Step Functions.
- `workflow_lambdas.tf`: Lambdas separadas por responsabilidade.
- `modules/api_gateway`: código legado não utilizado pela composição raiz; não é mais o caminho da API.

## Pré-requisitos

- Terraform >= 1.6.
- Python 3.12 e `pip`.
- `zip`.
- Credenciais AWS temporárias para IAM, Lambda, ALB, CloudFront, S3, DynamoDB, SQS e Step Functions.
- Listener HTTPS do ALB existente e uma prioridade livre para `/api/*`.
- ALB acessível pelo CloudFront, normalmente `internet-facing`, com certificado válido.
- Role `wafblocklist-readonly-query` previamente criada nas contas alvo e trust policy para a role central.

## Deploy

A partir da raiz:

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars
# Informe existing_alb_listener_arn e, ao usar o frontend, existing_alb_dns_name.

npm --prefix frontend run build
bash infra/build-lambda.sh
cd infra
terraform init
terraform fmt -recursive
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

O `build-lambda.sh` cria `.build/wafblocklist-lambda.zip` com a API e os handlers de workflow. O ZIP não é versionado; execute o script antes de cada plano após alterar o backend.

Depois do apply, os outputs relevantes são:

```bash
terraform output alb_listener_rule_arn
terraform output frontend_distribution_domain_name
terraform output audit_table_name
terraform output collection_queue_url
terraform output workflow_arn
```

## Variáveis principais

- `master_account_id`: conta central/management onde as Lambdas são executadas; vazio mantém mock mode.
- `target_role_name`: role read-only nas contas alvo.
- `existing_alb_listener_arn`: listener HTTPS do ALB existente. Sem esse valor, nenhum target group/regra ALB é criado.
- `existing_alb_dns_name`: DNS usado pelo CloudFront como origin `/api`.
- `alb_listener_rule_priority`: prioridade livre no listener.
- `enable_frontend_cloudfront`: habilita S3 privado + CloudFront.
- `frontend_source_path`: diretório local do build React, normalmente `../frontend/dist` quando executado dentro de `infra`.
- `require_auth`: exige identidade encaminhada pelo ALB para criar/aprovar planos.
- `execution_mode`: mantenha `dry-run` até a role mutável ser aprovada.
- `lambda_package_path`: ZIP gerado pelo script.

## Auditoria e aprovação

A API registra `request_id`, `plan_id`, ator autenticado, justificativa, IP de origem, user agent e eventos de criação/aprovação. A tabela DynamoDB usa `PK=REQUEST#<request_id>` e `SK=EVENT#<timestamp>#<event_id>`.

As chamadas efetivas nas contas alvo devem ser registradas pelo CloudTrail. O worker deve usar `STS AssumeRole` com `RoleSessionName` e `SourceIdentity` derivados do plano. Isso permite associar o usuário humano registrado no DynamoDB à role técnica que executou `WAFv2.UpdateIPSet`, `UpdateWebACL` ou outra alteração.

O endpoint público não executa o bloqueio. O plano precisa ser aprovado por outro ator, passa pelo Step Functions e somente então chega ao executor. O código entregue mantém o executor mutável bloqueado, retornando `409` até que a role de escrita e as condições de execução sejam configuradas.

## Segurança

1. Mantenha o bucket S3 privado e Block Public Access habilitado.
2. Use CloudFront OAC; não publique o endpoint website do S3.
3. Restrinja a permissão ALB → Lambda ao ARN do target group e à conta de origem.
4. Use alias `live`, não `$LATEST`, no target group.
5. Mantenha consulta e execução em roles diferentes.
6. Restrinja `sts:AssumeRole` às roles autorizadas e, para execução, exija `sts:SourceIdentity`.
7. Centralize CloudTrail em uma conta de segurança e configure retenção conforme compliance.
8. Não grave tokens, cookies ou credenciais nos logs.
9. Valide qualquer plano com `terraform plan` e examine especialmente alterações em IAM, CloudFront, listeners e roles.

## Testes

```bash
python -m pytest -q
npm run check
terraform fmt -check -recursive
terraform validate
terraform test
```

Os testes Python cobrem normalização, consulta read-only, criação de plano, request ID, auditoria e segregação entre solicitante e aprovador. Os testes Terraform devem ser atualizados quando os ARNs do ALB e os módulos finais forem conectados ao ambiente.

## Migração de uma instalação existente

Não aplique esta alteração diretamente em produção sem backup do state. A migração remove o arquivo raiz de API Gateway e instala uma nova rota `/api/*` no listener informado. O módulo antigo permanece no repositório para permitir migração controlada, mas não é mais referenciado.

Antes do apply:

1. Faça backup do state Terraform.
2. Confirme conta, região, ARN do listener, DNS do ALB e prioridade da regra.
3. Execute `terraform plan` e confirme que não existe destruição inesperada do ALB.
4. Valide o health check `/api/v1/health`.
5. Publique o frontend somente depois de validar a distribuição e o comportamento `/api/*`.
6. Mantenha `execution_mode = "dry-run"` até revisar a role mutável.

Não execute `terraform destroy` em produção sem aprovação explícita.
