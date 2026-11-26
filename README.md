# CloudFront WAF Blocklist

Aplicação para consultar e planejar bloqueios de IP, ASN e domínio no AWS WAFv2/CloudFront. A consulta permanece read-only; o executor mutável fica em uma Lambda de workflow, exige plano aprovado por outra pessoa e continua em `DRY-RUN` por padrão.

## Pré-requisitos

- Node.js 20+ e npm 10+;
- Python 3.11+;
- `python -m venv .venv` recomendado para isolar o backend.

## Execução local

Na raiz do projeto:

```bash
npm install
npm --prefix frontend install
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
npm run dev
```

O frontend ficará em `http://localhost:3000` e a API em `http://localhost:8000`. O Vite encaminha `/api` para o FastAPI.

O modo padrão é simulado. Para consultar uma Organization real localmente, copie `.env.example` para `.env`, defina `USE_MOCK_AWS=false` e use credenciais AWS cujo `GetCallerIdentity` retorne `AWS_MASTER_ACCOUNT_ID`.

Para validar o código:

```bash
npm run check
```

A documentação interativa da API fica em `http://localhost:8000/docs`.

## Endpoints iniciais

- `GET /api/v1/health` — status do serviço;
- `GET /api/v1/accounts` — contas mockadas ou subcontas ativas da AWS Organization, sem a master;
- `GET /api/v1/regions` — regiões AWS disponíveis para WAFv2 Regional;
- `POST /api/v1/targets/lookup` — recebe um IP, CIDR ou URL/domínio digitado pelo usuário e devolve o alvo normalizado;
- `POST /api/v1/targets/query` — consulta o alvo nas contas selecionadas em modo AWS read-only, no escopo CloudFront, Regional ou `ALL` (ambos);
- `POST /api/v1/validate` — validação e normalização do payload;
- `POST /api/v1/plans` — cria plano DRY-RUN;
- `GET /api/v1/plans/{plan_id}` — consulta plano em memória.

## Execução WAF controlada

`backend/app/integrations/aws/waf_blocklist.py` porta a lógica do script operacional
para um executor isolado do adapter read-only. Ele normaliza IPv4/IPv6, ASNs e
domínios (inclusive `.onion`), mantém os domínios estáveis em até oito Regex
Pattern Sets, cria/atualiza o Rule Group `ccoe-blocklist-rg`, migra regras inline
antigas da Web ACL e associa distribuições CloudFront somente quando solicitado.

O caminho público cria e aprova planos, mas nunca chama mutações. A Lambda
`execute_approved_handler` só aceita `status=QUEUED`, `approved=true` e atores
distintos para solicitação e aprovação. Mesmo nesse caminho, a aplicação real só
é permitida quando `EXECUTION_MODE=apply`; o valor padrão é `dry-run`. A role
`AWS_EXECUTION_ROLE_NAME` é separada de `AWS_ROLE_NAME` e deve ser revisada com
least privilege antes de habilitar apply. Distribuições que já possuem outro WAF
continuam como decisão manual.

## Próximas etapas

1. Criar/persistir o payload completo do plano no DynamoDB antes do Map do Step Functions.
2. Revalidar `LockToken` imediatamente antes de cada mutação e adicionar alarmes/rollback operacional.
3. Integrar autenticação corporativa OIDC/Cognito e validar claims/grupos no backend.

Na interface, a primeira etapa **Consulta** possui o campo **Qual IP ou URL você quer localizar?**. O usuário informa um alvo e a aplicação consulta automaticamente todas as contas conectadas, sem exigir seleção manual de contas. Depois do resultado, o fluxo permite continuar para o plano de bloqueio. Exemplos aceitos:

- `192.0.2.10`, normalizado para `192.0.2.10/32`;
- `198.51.100.0/24`, mantido como CIDR;
- `2001:db8::1`, normalizado para `2001:db8::1/128`;
- `https://Example.com/path`, normalizado para `example.com`.

O endpoint faz validação e normalização; ele não consulta DNS ou threat intelligence nesta etapa. No modo mock, o adapter usa dados simulados. No modo AWS, `AWS_MASTER_ACCOUNT_ID` identifica a conta de gerenciamento da Organization; as credenciais da aplicação devem pertencer a essa conta. O backend valida a identidade, lista as contas ativas via AWS Organizations, exclui a master e assume `AWS_ROLE_NAME` em cada subconta. Nenhuma credencial AWS deve ser colocada no frontend, em arquivos versionados ou em logs.

## Consulta nas contas conectadas

Quando `AWS_MASTER_ACCOUNT_ID` estiver configurado e `USE_MOCK_AWS=false`, o backend exige credenciais da conta master `588361999793`, enumera as subcontas ativas da Organization via `organizations:ListAccounts` e assume `AWS_ROLE_NAME` em cada uma via STS. A role da aplicação só pode assumir essa role nomeada dentro da mesma Organization; cada subconta precisa ter a role read-only criada e confiar na role da aplicação. A interface consulta o CloudFront global em `us-east-1` e o WAF Regional em todas as regiões comerciais disponíveis no catálogo WAFv2 do botocore instalado.

Ao clicar em **Consultar nas contas**, o backend faz somente leituras. No escopo CloudFront, procura IPv4/IPv6 nos IP Sets `ccoe-blocklist-ipv4` e `ccoe-blocklist-ipv6`, procura domínios na regra `block-domains` da Web ACL `ccoe-cloudfront-blocklist` e lista as distribuições CloudFront associadas a essa Web ACL quando o alvo é encontrado. No escopo Regional, consulta os IP Sets e Web ACLs de cada região, procurando os endereços IP e a regra `block-domains`. Cada resultado é identificado por escopo e região; falhas de acesso ou regiões não habilitadas são apresentadas como erros, sem indicar falsamente que a busca foi completa. A API ainda aceita consultas individuais `CLOUDFRONT` e `REGIONAL`. Nenhuma criação, atualização ou associação é executada.

Uma busca em muitas contas e regiões pode exceder o tempo limite do API Gateway (até 30 segundos); a execução assíncrona ainda é um incremento pendente. A lista de regiões depende da versão do botocore instalado e inclui regiões opt-in que podem não estar habilitadas em todas as contas.

A role da aplicação precisa de `organizations:ListAccounts`, `sts:GetCallerIdentity`, `sts:AssumeRole` e `sts:SetSourceIdentity`, limitada à role read-only dentro da Organization. A role assumida em cada subconta deve permitir somente leituras como `wafv2:ListIPSets`, `wafv2:GetIPSet`, `wafv2:ListWebACLs`, `wafv2:GetWebACL` e `cloudfront:ListDistributions`. Sua trust policy deve confiar na role da Lambda e exigir o External ID `wafblocklist-target-<ID_DA_CONTA>-v1` e uma Source Identity `waf-query-*`. O resultado informa por conta se o alvo foi encontrado, não encontrado ou se houve erro de autorização/conectividade.

## Testes

Instale as dependências de desenvolvimento e execute a suíte completa:

```bash
.venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/pytest
```

A suíte cobre a normalização unitária de IPv4, IPv6, CIDR e URL/domínio, o comportamento do adapter mockado e os endpoints FastAPI de lookup e consulta global por conta. Os testes usam o modo mock e não fazem chamadas ou alterações na AWS.

## Provisionamento AWS com Terraform

O diretório [`infra/`](infra/) provisiona a API FastAPI como Lambda Python 3.12 atrás de um **API Gateway REST privado**, protegido por Interface VPC Endpoint, além de tabela DynamoDB de auditoria, filas SQS, Step Functions e frontend React em S3 privado servido pelo CloudFront com OAC. Consulte [`infra/README.md`](infra/README.md) e [`docs/architecture-private-api-gateway.md`](docs/architecture-private-api-gateway.md).

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars
bash infra/build-lambda.sh
terraform -chdir=infra init
terraform -chdir=infra plan
```

Para a arquitetura vigente e as políticas cross-account, consulte [`docs/architecture-private-api-gateway.md`](docs/architecture-private-api-gateway.md), [`docs/terraform-infrastructure-strategy.md`](docs/terraform-infrastructure-strategy.md) e [`docs/iam-cross-account-security.md`](docs/iam-cross-account-security.md). O documento [`docs/architecture-s3-alb-lambda-options.md`](docs/architecture-s3-alb-lambda-options.md) permanece como análise histórica da alternativa ALB.

## Arquitetura atual

- Frontend: S3 privado + CloudFront OAC, sem origin de API público.
- API curta: rede corporativa/VPN → Interface VPC Endpoint → API Gateway REST privado → Lambda FastAPI/Mangum.
- Consulta multi-conta: `request_id` + DynamoDB + Step Functions/SQS, com worker read-only por conta.
- Bloqueio: plano separado, aprovação explícita, auditoria de ator e executor mutável fora do endpoint público. O executor permanece `dry-run` até a role de escrita ser validada.
- Auditoria: eventos estruturados no DynamoDB, logs operacionais no CloudWatch e chamadas efetivas AWS rastreáveis pelo CloudTrail/STS `SourceIdentity`.

O perímetro corporativo ou um authorizer do API Gateway deve autenticar o usuário. Em produção, defina `REQUIRE_AUTH=true`; a API registra os headers de identidade encaminhados pelo mecanismo autenticador e não aceita o usuário informado pelo frontend como prova de autoria. O navegador precisa estar conectado à rede que alcança o VPC Endpoint privado.
