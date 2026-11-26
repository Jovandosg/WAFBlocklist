---
artifact_type: prd
prd_number: "001"
status: rascunho
priority: alta
created: 2026-11-26
depends_on: []
references:
  - README.md
  - TODO.md
  - docs/iam-cross-account-security.md
---

# PRD 001: Gestão auditada de blocklist WAF (consulta, plano e aprovação)

## 1. Contexto

- **Produto/área:** CloudFront WAF Blocklist, console interno de segurança/CCoE para operar blocklists de IP, ASN e domínio no AWS WAFv2 (CloudFront e Regional) em múltiplas contas de uma AWS Organization.
- **Estado atual:** o bloqueio é feito por script operacional manual, executado por pessoas com acesso direto às contas, sem consulta prévia padronizada, sem aprovação segregada e com rastreabilidade limitada. *(premissa — confirme ou corrija)*
- **Problema:** analistas de segurança precisam saber rapidamente se um alvo (IP, CIDR, domínio) já está bloqueado em alguma conta e, quando necessário, bloquear com segurança. Hoje isso é lento, sujeito a erro de formato/duplicidade e sem garantia de que quem pede não é quem aprova. *(premissa — confirme ou corrija)*

Detalhes técnicos (Lambda, API Gateway/ALB, Step Functions, DynamoDB, Terraform) estão no TRD e em `docs/`.

## 2. Solução proposta

### Visão de produto

- Uma aplicação web com fluxo guiado: **Consulta → Plano → Revisão → Aprovação → Execução controlada**.
- A consulta é somente leitura e cobre automaticamente todas as subcontas conectadas (a conta de gerenciamento é excluída).
- Toda mudança nasce como plano simulado (DRY-RUN), com justificativa, e só pode ser aplicada após aprovação por pessoa diferente do solicitante.
- Todo evento (solicitação, aprovação, execução) é auditado e correlacionável por `request_id`.

### Decisões de produto

1. Consultar antes de planejar: a primeira etapa pede apenas o alvo; a seleção manual de contas não é exigida. Motivo: reduzir fricção e evitar consulta parcial.
2. Nenhum alvo pré-configurado: IPs, ASNs e domínios entram somente por digitação do usuário. Motivo: evitar bloqueios indevidos por lista embutida.
3. DRY-RUN é o padrão; aplicação real é opt-in operacional e fora do fluxo público. Motivo: contenção de risco de bloqueio indevido.
4. Segregação de funções: solicitante ≠ aprovador. Motivo: controle de segurança e conformidade.
5. Associação a distribuições CloudFront somente quando a distribuição não possui WAF; WAF existente nunca é substituído. Motivo: não quebrar proteções atuais.

### Fora do escopo

- Consulta de DNS ou threat intelligence para enriquecer alvos *(premissa — confirme ou corrija)*.
- Alteração automática de distribuições que já possuem outro WAF (decisão manual).
- Gestão de usuários/grupos corporativos (login via OIDC/Cognito é tratado em PRD próprio).
- Desbloqueio emergencial com aplicação imediata, sem aprovação *(premissa — confirme ou corrija)*.

## 3. Funcionalidades

### US01: Consultar alvo em todas as contas

Como analista de segurança, quero informar um IP, CIDR ou URL/domínio e ver onde ele já está bloqueado, para decidir se preciso criar um bloqueio.

**Rules:**
- O alvo é normalizado: IPv4 vira `/32`, IPv6 vira `/128`, URL vira domínio em minúsculas sem esquema, caminho ou porta.
- A consulta cobre todas as subcontas ativas, em CloudFront, WAF Regional ou ambos (escopo `ALL`).
- O resultado é exibido por conta com um dos status: encontrado, não encontrado, parcial ou erro, indicando o local (IP Set, regra de domínios, associação CloudFront).
- A consulta nunca altera recursos AWS.
- Em modo simulado, os dados são fictícios e a interface indica isso.

**Edge cases:**
- Entrada inválida (ex.: `999.1.1.1`) → rejeitada com mensagem clara, sem consultar contas.
- Falha de acesso em uma conta → essa conta aparece como `erro` e as demais seguem exibidas.
- Resultado incompleto (ex.: região sem permissão) → status `partial` com os erros listados.
- Alvo vazio ou com mais de 2048 caracteres → rejeitado.

### US02: Montar plano de bloqueio

Como analista de segurança, quero montar um plano de adição/remoção de IPs, ASNs e domínios com justificativa, para solicitar a mudança de forma rastreável.

**Rules:**
- O plano aceita IPv4/CIDR, IPv6/CIDR, ASNs e domínios, para adicionar e remover.
- Entradas são normalizadas e deduplicadas; ASN aceita prefixo `AS`.
- Limites por regra: 100 ASNs e 80 domínios.
- Justificativa obrigatória (8 a 500 caracteres).
- Ao menos uma conta de destino é obrigatória.
- Associação a distribuições é opcional e só para distribuições sem WAF.

**Edge cases:**
- Entrada duplicada ou ao mesmo tempo em adicionar e remover → rejeitada ou consolidada com aviso *(premissa — confirme ou corrija)*.
- ASN fora de 1–4.294.967.295 → rejeitado.
- Mais de 100 ASNs ou 80 domínios → rejeitado com o limite informado.
- Distribuição já com WAF → marcada como decisão manual e não incluída na associação.

### US03: Revisar simulação antes de criar o plano

Como solicitante, quero ver um resumo das ações planejadas e a indicação de que nada será aplicado, para confirmar antes de registrar o plano.

**Rules:**
- A revisão mostra as ações por conta e o modo `DRY-RUN`.
- Frontend e backend aplicam a mesma validação.
- O plano criado recebe `request_id`, fica `READY_FOR_APPROVAL` e pode ser consultado por ID.

**Edge cases:**
- Plano inexistente → resposta "não encontrado".
- Solicitante não identificado → criação recusada (não autenticado).

### US04: Aprovar plano com segregação de funções

Como aprovador de segurança, quero aprovar com justificativa um plano criado por outra pessoa, para liberar a execução com controle.

**Rules:**
- A aprovação exige justificativa (8 a 500 caracteres).
- Solicitante e aprovador devem ser pessoas distintas.
- Plano aprovado passa para `QUEUED`; estados possíveis: `READY_FOR_APPROVAL`, `QUEUED`, `COMPLETED`, `FAILED`.

**Edge cases:**
- Solicitante tenta aprovar o próprio plano → recusado.
- Plano já aprovado ou fora de `READY_FOR_APPROVAL` → recusado com conflito.
- Aprovador não identificado → recusado (não autenticado).

### US05: Executar plano aprovado de forma controlada

Como responsável pela plataforma, quero que a aplicação real só ocorra para planos aprovados e com modo de apply habilitado, para evitar bloqueios acidentais.

**Rules:**
- A execução só aceita planos `QUEUED`, aprovados, com atores distintos.
- O modo padrão é `dry-run`; só aplica quando `EXECUTION_MODE=apply`.
- A execução cria/atualiza IP Sets, Regex Pattern Sets (domínios, até 8 sets) e o Rule Group `ccoe-blocklist-rg`, migra regras inline antigas da Web ACL e associa distribuições somente quando solicitado.
- O resultado de cada execução (sucesso/falha por conta) é registrado.

**Edge cases:**
- Plano sem aprovação ou com o mesmo ator → execução bloqueada.
- Capacidade dos sets excedida → falha explícita sem aplicação parcial silenciosa *(premissa — confirme ou corrija)*.
- Alteração concorrente no WAF (lock token inválido) → execução falha e pede nova tentativa (revalidação ainda pendente no TODO).
- Falha em uma conta → demais contas continuam e a falha é auditada *(premissa — confirme ou corrija)*.

### US06: Auditar todas as ações

Como auditor ou gestor de segurança, quero ver a trilha de eventos de um plano, para comprovar quem pediu, aprovou e executou o quê e por quê.

**Rules:**
- Cada evento registra `request_id`, ator, motivo, aprovação e horário.
- A trilha é consultável por plano.
- Eventos são persistidos de forma durável em produção; em desenvolvimento ficam em memória e em log estruturado.
- Nenhuma credencial é gravada em log ou exposta no frontend.

**Edge cases:**
- Falha ao gravar auditoria → a ação mutável não deve prosseguir *(premissa — confirme ou corrija)*.
- Consulta de auditoria de plano inexistente → "não encontrado".

## 4. Fluxo de negócio

```text
Informar alvo ──▶ Consulta em todas as contas
                       │
          já bloqueado? ├── sim ──▶ Encerrar (ou ajustar plano)
                       └── não ──▶ Montar plano + justificativa
                                        │
                                  Revisão DRY-RUN
                                        │
                              Plano READY_FOR_APPROVAL
                                        │
                      Aprovador ≠ solicitante? ── não ──▶ Recusado
                                        │ sim
                                      QUEUED
                                        │
                          EXECUTION_MODE=apply? ── não ──▶ Somente simulação
                                        │ sim
                                  Aplicação + auditoria
```

## 5. Critérios de aceite

### 5a. Critérios da feature

- [ ] **AC01 — Dado IP, CIDR ou URL válido, a consulta devolve o alvo normalizado e o status por subconta ativa, sem alterar recursos.**
  - **Razão de negócio:** dar visibilidade confiável antes de bloquear.
  - **Como verificar:** testes de API e execução em ambiente com contas reais ou mock; revisar CloudTrail sem chamadas de escrita.
- [ ] **AC02 — Entradas inválidas (IP, ASN, domínio, justificativa < 8 caracteres) são rejeitadas com mensagem clara em frontend e backend.**
  - **Razão de negócio:** evitar planos inválidos ou perigosos.
  - **Como verificar:** testes unitários de normalização e integração da API.
- [ ] **AC03 — Falha em uma conta não impede a exibição do resultado das demais.**
  - **Razão de negócio:** operação multi-conta resiliente.
  - **Como verificar:** simular erro de AssumeRole em uma conta.
- [ ] **AC04 — Todo plano criado exibe DRY-RUN e nenhuma mutação AWS ocorre no caminho público.**
  - **Razão de negócio:** contenção de risco.
  - **Como verificar:** revisão das permissões da role pública (read-only) e teste de API.
- [ ] **AC05 — Solicitante não consegue aprovar o próprio plano; planos fora de `READY_FOR_APPROVAL` não podem ser aprovados.**
  - **Razão de negócio:** segregação de funções.
  - **Como verificar:** testes de integração do endpoint de aprovação.
- [ ] **AC06 — A execução só ocorre com plano `QUEUED`, aprovado, atores distintos e `EXECUTION_MODE=apply`.**
  - **Razão de negócio:** impedir bloqueios acidentais.
  - **Como verificar:** testes unitários do handler de execução.
- [ ] **AC07 — Cada plano tem trilha de auditoria completa (solicitação, aprovação, execução) consultável por `request_id`.**
  - **Razão de negócio:** conformidade e investigação.
  - **Como verificar:** consultar `/plans/{id}/audit` e a tabela de auditoria.
- [ ] **AC08 — Distribuições com WAF existente nunca têm o WAF substituído.**
  - **Razão de negócio:** não remover proteções vigentes.
  - **Como verificar:** teste unitário do executor.
- [ ] **AC09 — A consulta em todas as subcontas conclui em até 60 s para até 50 contas.** *(premissa — confirme ou corrija)*
  - **Razão de negócio:** uso interativo durante resposta a incidente.
  - **Como verificar:** medição em ambiente real.

### 5b. Métricas de sucesso

| Métrica | Baseline (fonte) | Meta | Prazo | Mín. aceitável | Responsável |
|---|---|---|---|---|---|
| Tempo para consultar um alvo em todas as contas | A levantar (processo manual) | < 1 min | 1º trimestre pós-lançamento | < 5 min | Líder de segurança |
| % de bloqueios com plano aprovado e auditado | A levantar | 100% | 1º trimestre pós-lançamento | 95% | Líder de segurança |
| Bloqueios aplicados com erro de formato/duplicidade | A levantar | 0 | 1º trimestre pós-lançamento | < 2% | CCoE |

## 6. Riscos e dependências

| Risco | Impacto | Mitigação | Status |
|---|---|---|---|
| Bloqueio indevido de tráfego legítimo | Alto | DRY-RUN padrão, aprovação segregada, revisão prévia | Mitigado |
| Execução real habilitada sem revisão da role de escrita | Alto | Habilitar apply só após revisão de least privilege e alarmes | Pendente |
| Falta de autenticação corporativa real (identidade do ator) | Alto | Integração OIDC/Cognito com claims/grupos | Pendente |
| Plano completo não persistido antes da execução assíncrona | Médio | Persistir payload no DynamoDB | Pendente |
| Limites de capacidade do WAF (sets/regex) | Médio | Limites de entrada e distribuição estável em até 8 sets | Monitorando |

**Dependências:**

| Dependência | Tipo | Status | Impacto se bloqueada |
|---|---|---|---|
| Provedor de identidade corporativo (OIDC/Cognito) | Externa | Pendente | AC05, AC07 (ator confiável) |
| Roles cross-account read-only e de execução nas subcontas | Interna | Parcial | AC01, AC03, AC06 |
| Decisão de segurança para habilitar `apply` | Interna | Pendente | AC06 |

## 7. Referências

- [README.md](../../README.md) — visão geral, endpoints e execução controlada.
- [TODO.md](../../TODO.md) — status das entregas e pendências.
- [docs/iam-cross-account-security.md](../iam-cross-account-security.md) — modelo de acesso cross-account.

## 8. Registro de decisões

- **2026-11-26:** PRD retroativo cobrindo o fluxo completo consulta → plano → aprovação → execução → auditoria como uma única feature. Motivo: as partes só entregam valor em conjunto e compartilham as regras de segregação e auditoria. Sem dependências de outros PRDs (nenhum existente).
- **2026-11-26:** Autenticação OIDC/Cognito fica fora deste PRD. Motivo: pode amadurecer separadamente; é registrada como dependência.
