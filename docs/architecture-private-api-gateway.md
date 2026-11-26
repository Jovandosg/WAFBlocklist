# Arquitetura com API Gateway privado

## Decisão

A entrada HTTP da aplicação será um **Amazon API Gateway REST privado**, integrado diretamente à Lambda FastAPI. O API Gateway só aceitará chamadas provenientes dos Interface VPC Endpoints autorizados. O ALB existente não faz mais parte do caminho da aplicação.

```text
Usuário corporativo / rede conectada à VPC
                 |
                 v
      Interface VPC Endpoint
       com.amazonaws.<region>.execute-api
                 |
                 v
      API Gateway REST PRIVATE
        policy limitada ao vpce
                 |
                 v
          Lambda FastAPI
        alias live / Mangum
                 |
        +--------+---------+
        |                  |
        v                  v
 DynamoDB audit      Step Functions
        |                  |
        +--------+---------+
                 |
             SQS + DLQ

Frontend: S3 privado + CloudFront OAC
         (somente conteúdo estático)
```

## Acesso do frontend

Uma API Gateway privada não pode ser usada como origin público do CloudFront. Por isso, a distribuição CloudFront serve apenas os arquivos estáticos do React. O navegador chama o endpoint privado configurado em `VITE_API_BASE_URL` e precisa estar conectado à rede corporativa/VPC por VPN, Direct Connect ou outro caminho aprovado.

O build do frontend deve receber, por exemplo:

```bash
VITE_API_BASE_URL=https://<api-id>.execute-api.us-east-1.amazonaws.com/live \
  npm --prefix frontend run build
```

O endpoint continua usando o prefixo `/api/v1` da aplicação. O CORS deve conter o domínio real do frontend CloudFront.

## API Gateway e Lambda

O módulo `infra/modules/api_gateway` cria:

- REST API com `endpoint_configuration.types = ["PRIVATE"]`;
- política de recurso limitada a `aws:SourceVpce`;
- recurso proxy `/{proxy+}` para preservar todas as rotas FastAPI;
- integração `AWS_PROXY` com a Lambda;
- deployment e stage `live`;
- access logs no CloudWatch;
- permissão da Lambda restrita ao ARN de execução do API Gateway.

O módulo recebe `api_gateway_vpc_endpoint_ids`. A lista deve apontar para Interface VPC Endpoints existentes na VPC da aplicação. O Terraform não cria automaticamente a VPC, subnets ou security groups da organização.

## Segurança

A autorização de rede acontece em duas camadas:

1. DNS privado e routing do Interface VPC Endpoint;
2. resource policy do API Gateway exigindo `aws:SourceVpce`.

A autenticação de usuário deve ser adicionada no perímetro corporativo ou por authorizer do API Gateway antes de produção. O backend permanece configurado com `REQUIRE_AUTH=true` e registra a identidade encaminhada pelo mecanismo autenticador.

A Lambda não recebe credenciais do frontend. A role read-only de consulta continua separada da role de execução WAF. A execução de bloqueio permanece protegida por plano, aprovação de outro ator, Step Functions e auditoria DynamoDB.

## Observabilidade

- API Gateway: access logs com request ID, status, latência, IP de origem e VPC endpoint;
- Lambda: logs de aplicação e auditoria estruturada;
- DynamoDB: eventos por `REQUEST#request_id`;
- Step Functions: estados de coleta, aprovação e execução;
- CloudTrail: chamadas IAM, STS, WAFv2 e CloudFront.

## Operação Terraform

Antes do deploy:

1. Crie ou identifique o Interface VPC Endpoint `com.amazonaws.<region>.execute-api`.
2. Permita HTTPS `443` no security group do endpoint para as redes corporativas.
3. Informe `api_gateway_vpc_endpoint_ids` no `terraform.tfvars`.
4. Mantenha `execution_mode = "dry-run"`.
5. Faça `terraform plan` e confirme a política privada e a permissão Lambda.
6. Publique o frontend com `VITE_API_BASE_URL` apontando para o stage privado.

O API Gateway privado não deve ser acessado por um DNS público ou por uma chamada direta da Internet.
