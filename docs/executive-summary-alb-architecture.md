# Resumo executivo — Refatoração da arquitetura WAFBlocklist (histórico ALB)

> **Atualização:** a decisão vigente substitui o ALB por API Gateway REST privado + Lambda. Consulte [`architecture-private-api-gateway.md`](architecture-private-api-gateway.md) e [`infra/README.md`](../infra/README.md) para a topologia atual. As referências ao ALB neste documento são históricas.

**Documento para aprovação da gestão**
**Projeto:** WAFBlocklist
**Repositório:** `Jovandosg/WAFBlocklist`
**Data:** 19 de novembro de 2026
**Decisão histórica:** aprovar a migração do caminho de API Gateway para o ALB existente e a separação entre consulta, aprovação, execução e auditoria.

## 1. Objetivo da mudança

O WAFBlocklist automatiza a consulta de IPs, CIDRs, ASNs e domínios nas contas AWS e prepara planos de bloqueio em WAFv2/CloudFront. A arquitetura atual contém uma integração baseada em API Gateway e ainda mantém planos principalmente em memória.

A proposta é adequar o projeto ao cenário operacional definido pela organização:

- manter o frontend React em armazenamento estático;

- utilizar um **ALB já existente** como entrada da API;

- manter consultas cross-account somente leitura;

- executar consultas longas de forma assíncrona;

- separar planejamento, aprovação e execução de bloqueios;

- registrar quem solicitou, quem aprovou e qual identidade técnica executou cada alteração.

## 2. Decisão arquitetural recomendada

```
Usuário autenticado
       |
       v
CloudFront
  ├── frontend React -> S3 privado com OAC
  └── /api/*         -> ALB HTTPS existente
                              |
                              v
                       Target group Lambda
                              |
          +-------------------+-------------------+
          |                   |                   |
      API/read          criação de plano       aprovação
          |                   |                   |
          +-------------------+-------------------+
                              |
                              v
                    DynamoDB + Step Functions/SQS
                              |
                    Lambda collect-account
                              |
                       STS read-only
                              |
                    Contas AWS / WAFv2

       Plano aprovado
              |
              v
       Lambda execute-approved
              |
       STS + role de escrita separada
              |
       WAFv2/CloudFront, com auditoria
```

O diagrama completo está disponível em [architecture-alb-s3-lambda.mmd](architecture-alb-s3-lambda.mmd) e como imagem em [architecture-alb-s3-lambda.png](architecture-alb-s3-lambda.png).

![Diagrama da arquitetura S3, CloudFront, ALB existente, Lambdas, workflows e auditoria|width=477,height=162,id=Fz7leugC3he1AzDigPM8TH](https://private-us-east-1.manuscdn.com/sessionFile/frvOWiaS3ehZyEuBnY6LBC/sandbox/UHCmFZw4CQh7SBWRekL9lT-images_1795112799460_na1fn_L2hvbWUvdWJ1bnR1L3dhZmJsb2NrbGlzdC9kb2NzL2FyY2hpdGVjdHVyZS1hbGItczMtbGFtYmRh.png?Policy=eyJTdGF0ZW1lbnQiOlt7IlJlc291cmNlIjoiaHR0cHM6Ly9wcml2YXRlLXVzLWVhc3QtMS5tYW51c2Nkbi5jb20vc2Vzc2lvbkZpbGUvZnJ2T1dpYVMzZWhaeUV1Qm5ZNkxCQy9zYW5kYm94L1VIQ21GWnc0Q1FoN1NCV1Jla0w5bFQtaW1hZ2VzXzE3OTUxMTI3OTk0NjBfbmExZm5fTDJodmJXVXZkV0oxYm5SMUwzZGhabUpzYjJOcmJHbHpkQzlrYjJOekwyRnlZMmhwZEdWamRIVnlaUzFoYkdJdGN6TXRiR0Z0WW1SaC5wbmciLCJDb25kaXRpb24iOnsiRGF0ZUxlc3NUaGFuIjp7IkFXUzpFcG9jaFRpbWUiOjE3OTcyOTI4MDB9fX1dfQ__&Key-Pair-Id=K2QY5QTL8JSY6C&Signature=MEUCIQDRYFyoDOELQpYFo~ajkzgGXped1szjFOg4TtP0E7txLgIgUCW3jcfXElxDT0hxdRfmv8hqrk658v6o5Ta4Y2lqToE_)

## 3. Por que esta opção

### Benefícios técnicos

- Reutiliza o ALB já existente, evitando a criação de uma nova porta de entrada.

- Permite servir frontend e API sob uma origem lógica única via CloudFront.

- Mantém o bucket S3 privado, sem endpoint website público.

- Usa Lambda para os endpoints curtos e elimina a operação de servidores para a API.

- Permite escalar a consulta por conta AWS usando Step Functions e/ou SQS.

- Isola a role read-only da futura role de execução mutável.

- Permite rollback da API por alias de versão da Lambda.

- Reduz o acoplamento entre a requisição HTTP e uma consulta que pode atravessar várias contas e regiões.

### Benefícios de segurança

- A consulta não recebe permissões de escrita no WAF ou CloudFront.

- O bloqueio não é realizado diretamente pelo endpoint público.

- O plano precisa ser aprovado antes de chegar ao executor.

- O solicitante e o aprovador podem ser obrigatoriamente pessoas diferentes.

- O usuário é obtido da sessão autenticada, e não de um campo confiado do frontend.

- O `request_id`/`plan_id` correlaciona DynamoDB, CloudWatch, Step Functions, STS e CloudTrail.

- O `SourceIdentity` da sessão STS identifica a origem humana do comando técnico.

## 4. Como será registrado quem fez o bloqueio

Cada plano terá eventos de auditoria estruturados:

1. `BLOCK_PLAN_CREATED`: usuário, e-mail, grupos, IP, alvo, contas e justificativa.

1. `BLOCK_PLAN_APPROVED`: aprovador, data, justificativa e relação com o solicitante.

1. `BLOCK_EXECUTION_STARTED`: plano, conta, região e recurso alvo.

1. `BLOCK_APPLIED` ou `BLOCK_FAILED`: operação AWS, resultado, erro seguro e tentativa.

A trilha será distribuída entre:

- **DynamoDB:** contexto de negócio e identidade humana.

- **CloudWatch Logs:** detalhes operacionais das Lambdas e workers.

- **CloudTrail:** chamada efetivamente realizada na AWS, como `WAFv2.UpdateIPSet`.

- **STS:** `RoleSessionName` e `SourceIdentity` para ligar a role técnica ao plano.

- **ALB/CloudFront access logs:** evidência de acesso ao endpoint e latência.

O sistema poderá responder, em auditoria, quem solicitou, quem aprovou, qual IP/domínio foi bloqueado, em quais contas, qual recurso foi alterado e qual foi o resultado em cada conta.

## 5. Escopo da refatoração

A implementação preparada no projeto inclui:

- módulo Terraform `alb_lambda` para target group Lambda, alias, health check e regra `/api/*` do ALB existente;

- módulo Terraform `frontend` para S3 privado, OAC, CloudFront e origin ALB;

- DynamoDB de auditoria com PITR e TTL operacional;

- SQS com DLQ para desacoplamento de coleta;

- Step Functions para map por conta, aprovação e execução protegida;

- handlers Lambda separados para submissão, planejamento, coleta e execução;

- `request_id`, ator autenticado e eventos de auditoria no backend;

- endpoint de aprovação segregada;

- bloqueio do executor mutável em `dry-run` até a role de escrita ser aprovada;

- atualização do frontend para exibir aprovação e request ID;

- documentação de arquitetura, IAM, operação e migração;

- testes Python e Terraform atualizados para a integração ALB.

A implementação não aplica infraestrutura AWS automaticamente e não habilita bloqueios mutáveis em produção.

## 6. Impactos e custos operacionais

### Novos componentes

- CloudFront e S3 para o frontend.

- Target group Lambda e regra adicional no ALB existente.

- DynamoDB para auditoria e estado.

- SQS e DLQ para filas de coleta.

- Step Functions para orquestração.

- Lambdas adicionais para workers.

- CloudTrail e retenção de logs conforme política de segurança.

### Impacto esperado

O custo tende a permanecer baixo para uso moderado, pois S3, Lambda, DynamoDB sob demanda, SQS e Step Functions são cobrados por uso. Os principais pontos de controle de custo serão:

- número de execuções por conta e por região;

- volume e retenção de CloudWatch Logs;

- consultas completas em todas as regiões;

- distribuição CloudFront e transferência de dados;

- retenção de CloudTrail e armazenamento de auditoria.

Recomenda-se iniciar com `PAY_PER_REQUEST`, limites de concorrência, TTL operacional e alarmes de custo. A retenção de auditoria de compliance deve ser definida separadamente da retenção operacional.

## 7. Riscos e mitigação

| Risco | Mitigação |
| --- | --- |
| ALB existente ser interno ou não possuir listener HTTPS | Confirmar modo `internet-facing`, certificado, DNS e regras antes do apply |
| Prioridade de listener já estar ocupada | Reservar e validar `alb_listener_rule_priority` |
| Consulta cross-account exceder tempo da requisição | Retornar `202` com `request_id` e processar por Step Functions/SQS |
| Falha parcial em uma conta AWS | Worker por conta, status individual, retries e DLQ |
| Usuário ser falsificado no payload | Usar identidade OIDC/Cognito encaminhada pelo ALB e `REQUIRE_AUTH=true` |
| Execução indevida de bloqueio | Endpoint público não executa; aprovação, condição DynamoDB e role separada |
| Falta de rastreabilidade após `AssumeRole` | `SourceIdentity`, `RoleSessionName`, CloudTrail e correlação pelo `plan_id` |
| Mudança Terraform remover recursos existentes | Backup de state, `terraform plan` revisado e apply controlado |
| Limites da integração ALB-Lambda | Manter endpoints curtos, payload até 1 MB e resultados grandes no DynamoDB |

## 8. Plano de implantação por fases

### Fase 1 — Aprovação e preparação

- Aprovar este desenho.

- Confirmar conta/região do ALB.

- Confirmar ARN do listener HTTPS, DNS, certificado e prioridade disponível.

- Confirmar provedor OIDC/Cognito e grupos de operadores/aprovadores.

- Confirmar retenção de auditoria e CloudTrail.

### Fase 2 — Ambiente de desenvolvimento

- Aplicar S3/CloudFront e target group Lambda em ambiente dev.

- Validar `/api/v1/health` pelo ALB.

- Validar frontend pela distribuição CloudFront.

- Exercitar consulta mock e read-only.

- Validar eventos de criação e aprovação no DynamoDB.

### Fase 3 — Staging

- Conectar consultas reais cross-account read-only.

- Testar falhas de acesso, timeout, retries e DLQ.

- Conferir correlação entre DynamoDB, CloudWatch, Step Functions e CloudTrail.

- Executar somente dry-run e comparar o plano com o estado real do WAF.

### Fase 4 — Produção controlada

- Publicar frontend e API com alias versionado.

- Habilitar alarmes e dashboards.

- Manter o executor mutável bloqueado inicialmente.

- Liberar a role de escrita somente após aprovação de segurança e teste negativo.

- Habilitar execução real de forma gradual, com segregação de funções e rollback definido.

## 9. Aprovações solicitadas

Solicita-se à gestão aprovar:

1. o uso do ALB existente como entrada da API;

1. o uso de S3 privado + CloudFront OAC para o frontend;

1. o uso de Lambda para API curta e workers assíncronos;

1. o uso de DynamoDB, SQS e Step Functions para estado, auditoria e orquestração;

1. a segregação entre consulta read-only, aprovação e execução mutável;

1. a implantação inicial com executor em `dry-run`;

1. a evolução posterior para bloqueios reais somente após revisão da role de escrita.

## Conclusão

A alternativa A atende ao requisito de reutilizar o ALB existente sem perder as vantagens de uma arquitetura serverless. Ela transforma uma operação manual e potencialmente arriscada em um processo controlado: consultar, planejar, aprovar, executar e auditar. A principal decisão de segurança é manter o executor mutável separado e desabilitado até que a identidade, a aprovação e as permissões cross-account estejam comprovadas em staging.
