# CloudFront WAF Blocklist — Resumo executivo

Documento de apresentação para a gerência. Detalhes completos: [PRD 001](prds/001-gestao-auditada-de-blocklist-waf.md) (rascunho).

## O que é

Console web interno para consultar e bloquear IPs, ASNs e domínios maliciosos no AWS WAF, em todas as contas da Organization, com aprovação e trilha de auditoria.

## Problema

Hoje o bloqueio depende de um script manual executado por pessoas com acesso direto às contas: consulta lenta e não padronizada, risco de erro de formato ou duplicidade, e rastreabilidade limitada. *(premissa — confirme ou corrija)*

## Solução

Fluxo guiado em cinco passos:

1. **Consulta** — informar IP, CIDR ou URL e ver, por conta, se já está bloqueado (somente leitura).
2. **Plano** — montar a lista de bloqueios com justificativa obrigatória.
3. **Revisão** — simulação (DRY-RUN) mostrando exatamente o que mudaria, sem aplicar nada.
4. **Aprovação** — outra pessoa, diferente do solicitante, aprova com justificativa.
5. **Execução controlada** — só para planos aprovados e com a aplicação real habilitada; tudo auditado.

## Valor para o negócio

| Benefício | Como é entregue |
|---|---|
| Resposta mais rápida a incidentes | Consulta em todas as contas em um só lugar |
| Menos risco de bloqueio indevido | DRY-RUN por padrão, revisão e aprovação segregada |
| Conformidade e auditoria | Registro de quem pediu, aprovou e executou, com motivo |
| Menos erro operacional | Validação e normalização automática de entradas |
| Proteções existentes preservadas | WAF já associado a uma distribuição nunca é substituído |

## Estado atual

**Pronto:** consulta, plano, revisão DRY-RUN, aprovação segregada, auditoria, infraestrutura em Terraform e testes automatizados.

**Pendente antes de aplicar bloqueios reais:**

- Login corporativo real (OIDC/Cognito) para identificar com segurança quem pede e quem aprova.
- Persistir o plano completo antes da execução assíncrona.
- Revalidar o bloqueio de concorrência (LockToken) a cada alteração.
- Revisão da role de escrita (menor privilégio), segregação de funções e alarmes.

## Riscos principais

| Risco | Mitigação |
|---|---|
| Bloqueio indevido de tráfego legítimo | DRY-RUN padrão, revisão e aprovação por outra pessoa |
| Execução real habilitada sem revisão de permissões | Habilitar só após revisão de segurança |
| Identidade do ator não confiável sem login corporativo | Integração OIDC/Cognito antes do go-live |

## Metas propostas

| Métrica | Meta |
|---|---|
| Tempo para consultar um alvo em todas as contas | < 1 minuto |
| Bloqueios com plano aprovado e auditado | 100% |
| Bloqueios aplicados com erro de formato/duplicidade | 0 |

*(baselines a levantar com o processo manual atual)*

## Decisões solicitadas à gerência

1. Aprovar o escopo e as metas propostas.
2. Priorizar a integração com o provedor de identidade corporativo.
3. Definir responsável e prazo para a revisão de segurança que habilita a aplicação real.
