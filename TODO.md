# TODO — CloudFront WAF Blocklist

## Boilerplate full-stack executável — concluído

- [x] O projeto contém frontend React/TypeScript e backend FastAPI/Python em diretórios separados.
- [x] Existe configuração de desenvolvimento local, incluindo instalação, execução e proxy entre frontend e backend.
- [x] Existe documentação de execução local e dos limites do boilerplate.

## Formulário de plano de bloqueio — concluído

- [x] A interface permite selecionar uma ou mais contas AWS a partir de dados mockados.
- [x] Permite adicionar e remover IPv4/CIDR, IPv6/CIDR, ASNs e domínios.
- [x] Permite planejar associação somente a distribuições sem WAF e não substitui associações existentes.
- [x] Exige justificativa da mudança.

## Validação e DRY-RUN — concluído

- [x] Frontend e backend validam campos obrigatórios, formatos inválidos e duplicidades.
- [x] A aplicação gera uma simulação com resumo das ações planejadas.
- [x] Indica claramente que nenhuma alteração real será aplicada.
- [x] Existe uma etapa de revisão antes da criação do plano final.

## API, auditoria e extensibilidade — concluído

- [x] Existe health check.
- [x] Existe API para contas mockadas, validação e criação/consulta de planos.
- [x] A integração AWS está isolada em adapter/serviço mockado.
- [x] A estrutura permite auditoria, aprovação e execução assíncrona futuras.

## Próximos incrementos

- [x] O usuário informa IP, CIDR ou URL/domínio em um campo único, pesquisa o formato e visualiza a lista normalizada de alvos antes da revisão.
- [x] O sistema não possui IPs ou URLs de bloqueio pré-configurados; os alvos entram somente a partir da entrada do usuário.
- [x] O usuário pode consultar o alvo nas contas selecionadas e visualizar, por conta, se ele foi encontrado em IP Sets, regra de domínios da Web ACL ou associações CloudFront.
- [x] A primeira etapa da aplicação solicita o IP ou URL antes de qualquer seleção de contas e consulta automaticamente todas as contas conectadas.

- [x] Registrar `request_id`, ator, motivo, aprovação e eventos no DynamoDB quando `AUDIT_TABLE_NAME` estiver configurado; em desenvolvimento, manter os eventos em memória e no log estruturado.
- [x] Adicionar endpoint de aprovação separada e impedir que o solicitante aprove o próprio plano.
- [x] Adicionar composição Terraform para S3 privado + CloudFront OAC, API Gateway REST privado via VPC Endpoint → Lambda, DynamoDB, SQS/DLQ e Step Functions.
- [x] Criar handlers Lambda separados para submissão, planejamento, coleta e execução protegida.
- [x] Adicionar executor boto3 separado para IP Sets, Regex Pattern Sets, Rule Group, migração da Web ACL e associação opcional de distribuições; manter o adapter público read-only.
- [x] Bloquear execução sem aprovação explícita, exigir solicitante e aprovador distintos e manter `EXECUTION_MODE=dry-run` como padrão.
- [x] Adicionar testes unitários de normalização, ASNs, `.onion`, empacotamento de regex, capacidade dos sets, regras WAF e gate de aprovação.
- [ ] Persistir o payload completo do plano no DynamoDB antes do Map do Step Functions para execução em uma Lambda separada.
- [ ] Integrar o perímetro corporativo/authorizer do API Gateway a um provedor OIDC/Cognito real e validar claims/grupos no backend.
- [ ] Habilitar a aplicação mutável real somente após revisão da role de escrita, segregação de funções e alarmes.
- [ ] Revalidar `LockToken` imediatamente antes de cada alteração real.
