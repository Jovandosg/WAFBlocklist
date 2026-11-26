# Guia de Deploy AWS — WAFBlocklist

**Público:** Analista DevOps Júnior  
**Arquitetura:** API Gateway REST privado + Lambda + DynamoDB + SQS/Step Functions + S3/CloudFront  
**Região padrão:** `us-east-1`  
**Modo inicial obrigatório:** `EXECUTION_MODE=dry-run`

---

## 1. Objetivo

Este documento descreve o procedimento para publicar o WAFBlocklist na AWS com Terraform.

A solução possui dois fluxos separados:

1. **Consulta e planejamento:** leitura do AWS WAF/CloudFront, criação de plano e aprovação;
2. **Execução controlada:** workflow assíncrono com Step Functions, Lambda executor e auditoria DynamoDB.

O executor de bloqueios permanece em `dry-run` por padrão. O deploy deste guia não executa bloqueios reais no AWS WAF.

A topologia final é:

```text
Usuário corporativo / VPN
        |
        v
Interface VPC Endpoint: execute-api
        |
        v
API Gateway REST PRIVATE
        |
        v
Lambda FastAPI/Mangum
        |
        +--> DynamoDB de auditoria
        +--> Step Functions
                 |
                 +--> SQS + DLQ
                 +--> Lambdas de coleta e execução

S3 privado --> CloudFront OAC --> frontend React estático
```

> **Importante:** API Gateway privado não pode ser origin público do CloudFront. O CloudFront serve somente o frontend. O navegador acessa o endpoint privado diretamente e precisa estar em uma rede com acesso ao VPC Endpoint, normalmente por VPN, Direct Connect ou rede corporativa integrada à VPC.

---

## 2. Responsabilidades e controles

O analista DevOps deve:

- utilizar uma conta AWS e uma região previamente aprovadas;
- trabalhar com uma role de deploy temporária ou federada;
- revisar o `terraform plan` antes do `apply`;
- confirmar que o API Gateway está como `PRIVATE`;
- confirmar que o acesso está limitado aos VPC Endpoints autorizados;
- manter `execution_mode = "dry-run"`;
- não colocar credenciais AWS, PAT ou tokens em arquivos versionados;
- registrar o resultado do deploy na change/task correspondente.

O analista **não deve**:

- executar `terraform destroy` sem aprovação;
- usar `git push --force`;
- habilitar bloqueios WAF reais sem aprovação de Segurança;
- alterar a role cross-account sem revisão de IAM;
- abrir o security group do VPC Endpoint para `0.0.0.0/0`.

---

## 3. Pré-requisitos locais

Instale ou confirme as ferramentas abaixo:

```bash
aws --version
terraform version
git --version
node --version
npm --version
python3 --version
zip -v
```

Versões recomendadas:

- Terraform `>= 1.6`;
- Python `3.11+`;
- Node.js `20+`;
- npm `10+`;
- AWS CLI v2;
- Git.

Caso alguma ferramenta não esteja disponível, solicite a instalação conforme o padrão corporativo. Não instale ferramentas de produção manualmente em uma máquina compartilhada sem aprovação.

---

## 4. Acessar o repositório

Na máquina do analista:

```bash
mkdir -p ~/einstein
cd ~/einstein
```

Se o repositório ainda não existir:

```bash
git clone https://github.com/Jovandosg/WAFBlocklist.git
cd WAFBlocklist
```

Se o repositório foi recebido por Git Bundle, importe os commits antes do deploy:

```bash
git fetch ../wafblocklist-private-api-gateway.bundle \
  refs/heads/main:refs/remotes/bundle/private-api

git checkout main
git merge --ff-only bundle/private-api
```

Confirme a versão:

```bash
git log --oneline --decorate -5
```

A versão da arquitetura privada deve conter o commit:

```text
fd962ff refactor(infra): replace ALB with private API Gateway
```

Confirme que o working tree está limpo:

```bash
git status
```

---

## 5. Configurar credenciais AWS

Use preferencialmente AWS SSO ou uma role federada. Evite chaves permanentes.

Exemplo com profile:

```bash
aws configure sso
aws sso login --profile wafblocklist-deploy
export AWS_PROFILE=wafblocklist-deploy
export AWS_REGION=us-east-1
```

Confirme a identidade:

```bash
aws sts get-caller-identity
```

Valide:

- Account ID corresponde à conta de gerenciamento/aplicação aprovada;
- a identidade possui permissão para Terraform, Lambda, API Gateway, IAM, DynamoDB, SQS, Step Functions, S3 e CloudFront;
- a sessão ainda não está expirada.

Não prossiga se a conta retornada não for a conta esperada.

---

## 6. Confirmar a infraestrutura de rede

O API Gateway privado exige um **Interface VPC Endpoint** para o serviço:

```text
com.amazonaws.us-east-1.execute-api
```

Você deve receber da equipe de infraestrutura:

- VPC ID;
- ID do VPC Endpoint, no formato `vpce-...`;
- subnets privadas utilizadas pelo endpoint;
- security group do endpoint;
- redes corporativas autorizadas;
- confirmação de que o Private DNS está habilitado;
- confirmação de que VPN/Direct Connect possui rota para a VPC.

Consulte os endpoints existentes:

```bash
aws ec2 describe-vpc-endpoints \
  --filters Name=service-name,Values=com.amazonaws.us-east-1.execute-api \
  --query 'VpcEndpoints[].{Id:VpcEndpointId,State:State,VpcId:VpcId,PrivateDns:PrivateDnsEnabled,Subnets:SubnetIds,Groups:Groups[*].GroupId}' \
  --output table
```

O endpoint deve estar com:

```text
State = available
PrivateDns = True
```

### 6.1 Security group do VPC Endpoint

O security group deve permitir somente HTTPS:

```text
Protocolo: TCP
Porta: 443
Origem: CIDRs ou security groups da rede corporativa autorizada
```

Não utilize:

```text
0.0.0.0/0
```

### 6.2 Testar DNS privado

A partir de uma máquina conectada à VPN/rede corporativa, teste a resolução do endpoint do serviço:

```bash
nslookup execute-api.us-east-1.amazonaws.com
```

O resultado deve resolver para endereços privados quando o Private DNS estiver corretamente configurado.

---

## 7. Configurar o Terraform

Entre no diretório de infraestrutura:

```bash
cd ~/einstein/WAFBlocklist/infra
```

Crie o arquivo local de variáveis:

```bash
cp terraform.tfvars.example terraform.tfvars
```

Edite o arquivo:

```bash
nano terraform.tfvars
```

Exemplo mínimo:

```hcl
aws_region       = "us-east-1"
environment      = "dev"
project_name     = "wafblocklist"
master_account_id = "123456789012"

target_role_name    = "wafblocklist-readonly-query"
execution_role_name = "OrganizationAccountAccessRole"

cors_origins = "http://localhost:3000"

api_gateway_vpc_endpoint_ids = [
  "vpce-0123456789abcdef0"
]

enable_frontend_cloudfront = false
frontend_source_path        = "../frontend/dist"

require_auth   = true
execution_mode = "dry-run"
```

Substitua:

- `master_account_id` pelo ID real da conta de gerenciamento;
- `vpce-0123456789abcdef0` pelo ID real do VPC Endpoint;
- `target_role_name` pela role read-only aprovada;
- `execution_role_name` pela role de execução aprovada, sem habilitar o apply real.

O arquivo `terraform.tfvars` é local e não deve ser commitado.

Confirme que ele está ignorado:

```bash
git check-ignore -v terraform.tfvars
```

---

## 8. Preparar dependências da aplicação

Na raiz do projeto:

```bash
cd ~/einstein/WAFBlocklist
npm install
npm --prefix frontend install
```

Para o backend:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
pip install -r backend/requirements-dev.txt
```

Execute os testes antes do build:

```bash
python -m pytest -q
npm run check
```

---

## 9. Construir o pacote da Lambda

Ainda na raiz do projeto:

```bash
bash infra/build-lambda.sh
```

Confirme o artefato:

```bash
ls -lh .build/wafblocklist-lambda.zip
```

O arquivo ZIP não deve ser commitado.

Verifique:

```bash
git status --short
```

---

## 10. Inicializar e validar o Terraform

```bash
cd ~/einstein/WAFBlocklist/infra
terraform init
terraform fmt -check -recursive
terraform validate
```

Se `terraform validate` falhar, não execute `apply`. Corrija o erro ou encaminhe o log ao responsável pela infraestrutura.

Confira o módulo principal:

```bash
grep -n -A20 -B5 'module "api_gateway"' main.tf
```

O módulo será criado quando houver VPC Endpoint configurado:

```hcl
count = length(var.api_gateway_vpc_endpoint_ids) > 0 ? 1 : 0
```

---

## 11. Deploy em duas fases

O deploy deve ser feito em duas fases porque o build do frontend precisa conhecer o endpoint do API Gateway, enquanto o domínio CloudFront só existe depois que o frontend é criado.

### Fase 1 — API, Lambda, DynamoDB e workflows

Mantenha no `terraform.tfvars`:

```hcl
enable_frontend_cloudfront = false
execution_mode             = "dry-run"
```

Gere o plano:

```bash
terraform plan -out=phase1.tfplan
```

Revise:

```bash
terraform show -no-color phase1.tfplan > /tmp/wafblocklist-phase1-plan.txt
grep -n -E 'api_gateway|lambda|dynamodb|sqs|step_function' /tmp/wafblocklist-phase1-plan.txt
```

Procure especificamente:

```bash
grep -n -A20 -B5 \
'aws_api_gateway_rest_api.private' \
/tmp/wafblocklist-phase1-plan.txt
```

Confirme no plano:

- API Gateway com endpoint `PRIVATE`;
- VPC Endpoint autorizado;
- integração `AWS_PROXY` com Lambda;
- permissão `apigateway.amazonaws.com` para invocar a Lambda;
- DynamoDB com encryption e point-in-time recovery;
- SQS com DLQ;
- Step Functions;
- nenhuma permissão de bloqueio real sendo habilitada indevidamente.

Depois da revisão e aprovação da change:

```bash
terraform apply phase1.tfplan
```

Obtenha o endpoint privado:

```bash
terraform output -raw private_api_endpoint
```

Exemplo:

```text
https://abc123.execute-api.us-east-1.amazonaws.com/live
```

Esse endpoint só funcionará a partir de uma rede autorizada ao VPC Endpoint.

### Fase 2 — Frontend S3 + CloudFront

Salve o endpoint:

```bash
export PRIVATE_API_ENDPOINT="$(terraform output -raw private_api_endpoint)"
echo "$PRIVATE_API_ENDPOINT"
```

Volte à raiz e construa o frontend com a URL privada:

```bash
cd ~/einstein/WAFBlocklist
VITE_API_BASE_URL="$PRIVATE_API_ENDPOINT" npm --prefix frontend run build
```

Atualize o `terraform.tfvars`:

```hcl
enable_frontend_cloudfront = true
```

Se o backend ainda não conhecer o domínio CloudFront, mantenha temporariamente o valor de desenvolvimento em `cors_origins` para concluir a criação. Gere e revise o plano:

```bash
cd infra
terraform plan -out=phase2.tfplan
terraform show -no-color phase2.tfplan > /tmp/wafblocklist-phase2-plan.txt
```

Revise os recursos:

```bash
grep -n -E 'frontend|cloudfront|s3_bucket|api_gateway' /tmp/wafblocklist-phase2-plan.txt
```

Após aprovação:

```bash
terraform apply phase2.tfplan
```

Obtenha o domínio do frontend:

```bash
terraform output -raw frontend_distribution_domain_name
```

Atualize `cors_origins` com o domínio real, por exemplo:

```hcl
cors_origins = "https://d123example.cloudfront.net"
```

Aplique a alteração da variável da Lambda:

```bash
terraform plan -out=phase3-cors.tfplan
terraform apply phase3-cors.tfplan
```

Se o domínio CloudFront definitivo for alterado posteriormente, repita o build do frontend somente se a URL da API também mudar.

---

## 12. Validações pós-deploy

### 12.1 Estado Terraform

```bash
terraform state list | grep -E \
'api_gateway|lambda|dynamodb|sqs|step_function|frontend'
```

Você deve encontrar recursos semelhantes a:

```text
module.api_gateway[0].aws_api_gateway_rest_api.private
module.api_gateway[0].aws_api_gateway_resource.proxy
module.api_gateway[0].aws_api_gateway_method.proxy
module.api_gateway[0].aws_api_gateway_integration.proxy
module.api_gateway[0].aws_api_gateway_stage.private
module.api_gateway[0].aws_lambda_permission.api_gateway
module.lambda.aws_lambda_function.api
aws_dynamodb_table.audit
aws_sqs_queue.collection
aws_sfn_state_machine.waf
```

### 12.2 API privada

A partir de uma máquina na rede autorizada:

```bash
API_URL="$(terraform output -raw private_api_endpoint)"
curl -i "$API_URL/api/v1/health"
```

Resposta esperada:

```json
{
  "status": "ok",
  "service": "wafblocklist-api"
}
```

A partir de uma máquina fora da rede autorizada, a chamada deve falhar. Isso comprova que o API Gateway não está publicamente acessível.

### 12.3 Frontend

Abra o domínio CloudFront a partir de uma máquina com acesso ao VPC Endpoint.

Verifique no navegador:

- a página React é carregada;
- `GET /api/v1/health` retorna sucesso;
- a lista de contas é carregada;
- uma consulta de IP/domínio retorna resultado;
- nenhuma chamada aponta para um ALB antigo;
- nenhuma credencial aparece no DevTools ou no código JavaScript.

### 12.4 Auditoria DynamoDB

Consulte a tabela pelo AWS CLI somente com permissões autorizadas:

```bash
aws dynamodb describe-table \
  --table-name "$(terraform output -raw audit_table_name)"
```

Após uma chamada autenticada, consulte os eventos pelo `request_id`. Em produção, use a ferramenta corporativa de auditoria; evite consultar dados sensíveis diretamente sem necessidade operacional.

### 12.5 Logs

Lambda:

```bash
aws logs tail \
  "/aws/lambda/$(terraform output -raw lambda_function_name)" \
  --follow \
  --since 10m
```

API Gateway:

```bash
aws logs tail \
  "/aws/apigateway/wafblocklist-dev" \
  --follow \
  --since 10m
```

Não copie tokens, cookies ou dados pessoais dos logs para tickets.

---

## 13. Validação do workflow

O fluxo esperado é:

```text
criar plano
    ↓
auditoria BLOCK_PLAN_CREATED
    ↓
aprovação por outro ator
    ↓
auditoria BLOCK_PLAN_APPROVED
    ↓
Step Functions
    ↓
coleta por conta
    ↓
executor aprovado
    ↓
DRY_RUN por padrão
```

Teste que:

- o solicitante não consegue aprovar o próprio plano;
- um plano sem aprovação não chega ao executor;
- o executor rejeita atores iguais;
- a execução em ambiente inicial retorna `DRY_RUN`;
- o DynamoDB registra `request_id`, ator, plano e status.

Não use dados de produção para testes sem aprovação formal.

---

## 14. Rollback

Antes de qualquer mudança, faça backup do state:

```bash
terraform state pull > "terraform-state-$(date +%Y%m%d-%H%M%S).json"
```

Para corrigir uma alteração de configuração:

1. reverta o arquivo `terraform.tfvars`;
2. execute `terraform plan` novamente;
3. confirme que a alteração é apenas a esperada;
4. execute `terraform apply` após nova aprovação.

Não execute:

```bash
terraform destroy
```

sem aprovação explícita e plano de recuperação.

Se o frontend apresentar erro após a publicação:

1. verifique `VITE_API_BASE_URL` no build;
2. verifique se a máquina tem acesso à VPN/VPC Endpoint;
3. verifique CORS;
4. verifique a resource policy do API Gateway;
5. verifique security group e DNS privado;
6. consulte logs de API Gateway e Lambda.

---

## 15. Troubleshooting rápido

### `ForbiddenException` ou HTTP 403 no API Gateway

Verifique:

```bash
aws apigateway get-rest-api \
  --rest-api-id "$(terraform output -raw private_api_id)"
```

Depois confirme:

- VPC Endpoint usado pelo cliente;
- `aws:SourceVpce` na resource policy;
- security group liberando TCP/443;
- rota VPN/Direct Connect;
- Private DNS habilitado.

### Frontend carrega, mas a API falha

Verifique:

```bash
grep -R "VITE_API_BASE_URL" -n frontend/dist || true
```

Também confirme no DevTools do navegador se a requisição está indo para:

```text
https://<api-id>.execute-api.us-east-1.amazonaws.com/live/api/v1/health
```

### Erro de CORS

Confirme que `cors_origins` contém o domínio exato, incluindo protocolo:

```hcl
cors_origins = "https://d123example.cloudfront.net"
```

Depois gere novo plano e atualize a Lambda.

### API Gateway privado não aparece no plano

Verifique:

```bash
grep -n -A15 'api_gateway_vpc_endpoint_ids' infra/terraform.tfvars
```

A lista não pode estar vazia:

```hcl
api_gateway_vpc_endpoint_ids = ["vpce-..."]
```

### Falha ao assumir role cross-account

Verifique:

- `AWS_MASTER_ACCOUNT_ID`;
- `AWS_ROLE_NAME`;
- trust policy da conta alvo;
- `sts:AssumeRole`;
- `sts:SetSourceIdentity`;
- External ID, quando aplicável;
- logs da Lambda.

### Terraform tenta remover recursos inesperados

Pare o deploy e salve o plano:

```bash
terraform show -no-color tfplan > /tmp/plan-review.txt
```

Não aceite o plano sem revisar:

- remoções de ALB antigo;
- mudanças de API Gateway;
- alterações de IAM;
- substituição de tabelas DynamoDB;
- alterações de VPC Endpoint;
- destruição de buckets S3.

---

## 16. Checklist final de entrega

- [ ] Conta AWS e região confirmadas.
- [ ] Profile/role AWS autenticada.
- [ ] VPC Endpoint `execute-api` existente e `available`.
- [ ] Private DNS habilitado.
- [ ] Security group restrito à rede corporativa.
- [ ] `terraform.tfvars` preenchido e não versionado.
- [ ] `execution_mode = "dry-run"`.
- [ ] Testes Python passaram.
- [ ] Check/build do frontend passaram.
- [ ] Lambda ZIP criado.
- [ ] `terraform validate` passou.
- [ ] `terraform plan` revisado e aprovado.
- [ ] API Gateway confirmado como `PRIVATE`.
- [ ] Endpoint privado testado pela VPN/rede autorizada.
- [ ] Frontend publicado no CloudFront.
- [ ] `VITE_API_BASE_URL` configurado no build.
- [ ] CORS atualizado com o domínio CloudFront.
- [ ] DynamoDB registrando auditoria.
- [ ] Logs Lambda/API Gateway disponíveis.
- [ ] Nenhum bloqueio real WAF executado.
- [ ] Resultado registrado na change/task.
