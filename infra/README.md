# Infraestrutura Terraform

Este diretório provisiona o WAFBlocklist com frontend React em S3 privado + CloudFront OAC, API FastAPI em Lambda atrás de um **API Gateway REST privado**, tabela DynamoDB de auditoria, filas SQS/DLQ e Step Functions para coleta, aprovação e execução controlada.

## Arquitetura

```text
Usuário corporativo / VPN
        |
        v
Interface VPC Endpoint execute-api
        |
        v
API Gateway REST PRIVATE
        |
        v
Lambda FastAPI + Mangum
        |
        +--> DynamoDB audit
        +--> Step Functions --> SQS/DLQ --> workers

S3 privado --> CloudFront OAC --> frontend estático
```

O CloudFront não é origin do API Gateway privado. O frontend usa `VITE_API_BASE_URL` para chamar o endpoint privado diretamente, a partir de uma rede com rota e DNS para o Interface VPC Endpoint.

O executor de bloqueios continua em `dry-run` por padrão. A role de consulta é read-only; a role de execução mutável deve ser criada e revisada separadamente antes de habilitar qualquer alteração no WAF.

## Organização

- `modules/lambda`: Lambda HTTP, alias `live`, IAM e CloudWatch Logs.
- `modules/api_gateway`: REST API privado, resource policy por VPC Endpoint, proxy FastAPI, stage e access logs.
- `modules/frontend`: bucket S3 privado, OAC, distribuição CloudFront e upload de `frontend/dist`.
- `workflow.tf`: DynamoDB de auditoria, SQS/DLQ e Step Functions.
- `workflow_lambdas.tf`: Lambdas separadas por responsabilidade.
- `modules/alb_lambda`: legado não referenciado pela composição raiz atual.

## Pré-requisitos

- Terraform >= 1.6.
- Python 3.12 e `pip`.
- `zip`.
- Credenciais AWS temporárias para IAM, Lambda, API Gateway, CloudFront, S3, DynamoDB, SQS e Step Functions.
- Interface VPC Endpoint existente para `com.amazonaws.<region>.execute-api`.
- Security group do endpoint permitindo HTTPS/443 somente das redes corporativas necessárias.
- Role `wafblocklist-readonly-query` previamente criada nas contas alvo e trust policy para a role central.

## Deploy

A partir da raiz:

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars
# Informe api_gateway_vpc_endpoint_ids com o(s) vpce-* existente(s).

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
terraform output private_api_endpoint
terraform output private_api_id
terraform output frontend_distribution_domain_name
terraform output audit_table_name
terraform output collection_queue_url
terraform output workflow_arn
```

O endpoint retornado só é acessível por meio do VPC Endpoint configurado. Para o build do frontend:

```bash
VITE_API_BASE_URL="$(terraform output -raw private_api_endpoint)" \
  npm --prefix frontend run build
```

## Variáveis principais

- `master_account_id`: conta central/management onde as Lambdas são executadas; vazio mantém mock mode.
- `target_role_name`: role read-only nas contas alvo.
- `execution_role_name`: role assumida somente pelo executor aprovado.
- `api_gateway_vpc_endpoint_ids`: lista de Interface VPC Endpoint IDs autorizados; o API Gateway não é criado quando a lista está vazia.
- `enable_frontend_cloudfront`: habilita S3 privado + CloudFront para o frontend estático.
- `frontend_source_path`: diretório local do build React, normalmente `../frontend/dist`.
- `require_auth`: exige identidade autenticada pelo perímetro corporativo/authorizer antes de criar ou aprovar planos.
- `execution_mode`: mantenha `dry-run` até a role mutável ser aprovada.
- `lambda_package_path`: ZIP gerado pelo script.

## Auditoria e aprovação

A API registra `request_id`, `plan_id`, ator autenticado, justificativa, IP de origem, user agent e eventos. A tabela DynamoDB usa `PK=REQUEST#<request_id>` e `SK=EVENT#<timestamp>#<event_id>`.

As chamadas efetivas nas contas alvo devem ser registradas pelo CloudTrail. O worker usa STS `AssumeRole` com `RoleSessionName` e `SourceIdentity` derivados do plano. Isso associa o usuário humano registrado no DynamoDB à role técnica que executou alterações no WAF.

O endpoint HTTP não executa o bloqueio. O plano precisa ser aprovado por outro ator, passa pelo Step Functions e somente então chega ao executor. O código entregue mantém o executor mutável em dry-run até que a role de escrita e as condições de execução sejam configuradas.

## Segurança

1. Mantenha o bucket S3 privado e Block Public Access habilitado.
2. Use CloudFront OAC; não publique o endpoint website do S3.
3. Restrinja o API Gateway pela resource policy a `aws:SourceVpce`.
4. Restrinja o security group do VPC Endpoint às redes corporativas necessárias.
5. Use autenticação corporativa/authorizer e `REQUIRE_AUTH=true` em produção.
6. Mantenha consulta e execução em roles diferentes.
7. Restrinja `sts:AssumeRole` às roles autorizadas e exija `sts:SourceIdentity` na execução.
8. Centralize CloudTrail em uma conta de segurança e configure retenção conforme compliance.
9. Não grave tokens, cookies ou credenciais nos logs.
10. Valide `terraform plan` e examine especialmente a resource policy privada, IAM, VPC Endpoint e permissões Lambda.

## Testes

```bash
python -m pytest -q
npm run check
terraform fmt -check -recursive
terraform validate
terraform test
```

## Migração

A troca do ALB para API Gateway privado altera o caminho de entrada. Faça backup do state antes do apply e confirme:

1. conta e região do API Gateway;
2. existência do Interface VPC Endpoint `execute-api`;
3. rotas e security groups para HTTPS/443;
4. `api_gateway_vpc_endpoint_ids` no `terraform.tfvars`;
5. `VITE_API_BASE_URL` usado no build do frontend;
6. CORS com o domínio real do CloudFront;
7. `execution_mode = "dry-run"`.

O módulo `alb_lambda` permanece apenas como código legado para referência histórica e não é instanciado pela composição raiz.
