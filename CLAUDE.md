# Explant — Guia para o Agente

Fonte de verdade do contexto do projeto (produto, componentes, stack, convenções, capabilities) e das regras dos artefatos: `openspec/config.yaml`. Comportamento: `openspec/specs/`. Este guia não repete nenhum dos dois.

## Regras globais

- **OpenSpec é obrigatório** para toda mudança de comportamento: `openspec/changes/<nome>/` antes do código, `openspec validate <nome> --strict`, arquivar junto do commit. Ficam fora só refactor sem efeito visível, testes, docs e ferramental.
- **Idioma:** artefatos e respostas em pt-BR; identificadores seguem o padrão do arquivo vizinho (o código atual usa português); campos da API mantêm o nome.
- **Só Claude:** skills e agentes do projeto em `.claude/skills/` e `.claude/agents/`. `.agents/skills/` é o depósito interno do CLI do OpenSpec (só `openspec*`, com links em `.claude/skills/`); não ponha nada lá.
- Rode `.claude/scripts/check-agent-system.sh` depois de mexer em qualquer agente, skill, neste arquivo ou no mapa.

## Como trabalhar: a sessão principal orquestra, os agentes executam

A change do OpenSpec é a unidade de trabalho. A sessão principal planeja, decide e monta o contexto; cada tarefa do `tasks.md` vai para um agente com contexto mínimo.

1. **Planejar:** `openspec-explore` → `openspec-propose`. As `rules` do `config.yaml` (fonte de verdade de contexto e regras) puxam `bmad-ux-design` e `bmad-architecture`.
2. **Gate:** `bmad-readiness-check` antes de `openspec-apply-change`.
3. **Implementar:** uma tarefa por chamada, com o pacote de contexto abaixo. Tarefas independentes podem rodar em paralelo.
4. **Verificar:** `runner` (comandos) e `reviewer` (diff da change).
5. **Atualizar micro skills (obrigatório, última tarefa de toda change):** `knowledge-curator` no modo `retro` atualiza as `kb-*` e o mapa com o diff e as lacunas da change; depois rode o script de verificação.
6. **Fechar:** `git-ops` (validar, commitar quando pedido, arquivar). A atualização das `kb-*` vai no mesmo commit.

Agente novo ou alterado em `.claude/agents/` só fica disponível depois de reiniciar o Claude Code.

**Não delegue** o que custa menos que delegar: poucas linhas num arquivo já lido, pergunta pontual, comando curto.

**Modelo e esforço por tarefa:** o padrão de cada agente está na tabela. Na chamada, ajuste para economizar tokens e tempo:
- tarefa pequena (mecânica, um arquivo, segue padrão já existente, sem decisão) → `model: haiku`, `effort: low`;
- tarefa ambígua, que cruza camadas ou com risco P0 → `effort: high` (e `model: opus` só se o resultado no padrão falhar).

### Pacote de contexto (formato obrigatório ao chamar um agente)

```
change: <nome> · tarefa: <n.m>        (ou: pedido: <uma frase>)
arquivos: <caminhos> + spec delta da capability (openspec/changes/<nome>/specs/<cap>/spec.md)
skills: <kb-a>, <kb-b>[, <lente extra>]
entrega: <o que devolver>
```

- Monte `skills:` com o **mapa** abaixo: as capabilities da change dão as `kb-*` e a área da tarefa (`[backend]`, `[frontend]`, `[testes]`, `[docs]`) dá o agente.
- `skills:` lista só `kb-*` e lentes extras (as lentes do papel já vêm no agente). O agente carrega essas skills, lê só a tarefa e os arquivos e termina com `Lacunas de contexto:`.
- Lacunas não vazias vão para a seção `## Lacunas de contexto` do `tasks.md` da change (fora das tarefas rastreadas).

## Agentes

| Agente | Modelo | Esforço | Quando usar |
|---|---|---|---|
| `scout` | haiku | low | localizar código, "onde/como está X", ler muito e devolver pouco |
| `runner` | haiku | low | rodar comandos (python, docker, curl, openspec); devolve só as falhas |
| `git-ops` | haiku | low | status, diff, commit quando pedido, `openspec validate/list/status/archive` |
| `analyst` | sonnet | medium | ideação, pesquisa de domínio/técnica, elicitação de requisitos |
| `pm` | sonnet | medium | visão de produto (`kb-product`), roadmap de changes |
| `ux-designer` | sonnet | medium | fluxos, telas e cenários de interface |
| `architect` | inherit | high | decisão que cruza camadas, design.md pesado, gate de prontidão |
| `backend` | sonnet | medium | tarefa em `proj-lambda/` ou `services/` |
| `frontend` | sonnet | medium | tarefa em `explant-web/` |
| `test-architect` | sonnet | medium | plano de testes, ATDD, ampliar/revisar testes, NFR, rastreabilidade |
| `reviewer` | sonnet | medium | revisão isolada de diff ou artefato (borda + adversarial) |
| `knowledge-curator` | sonnet | low | criar/atualizar `kb-*` e o mapa (`bootstrap`, `retro`) |

## Catálogo de skills (cada assunto tem um único dono)

- **Fluxo — OpenSpec (gerado pelo CLI, não editar):** `openspec`, `openspec-explore`, `openspec-propose`, `openspec-apply-change`, `openspec-update-change`, `openspec-sync-specs`, `openspec-archive-change`
- **Lentes — método BMAD, sem fatos do projeto:** `bmad-research`, `bmad-elicitation`, `bmad-product-brief`, `bmad-initiative-breakdown`, `bmad-ux-design`, `bmad-architecture`, `bmad-readiness-check`, `bmad-tea-test-design`, `bmad-tea-automate`, `bmad-tea-test-review`, `bmad-tea-nfr`, `bmad-tea-trace`, `bmad-review-edge-case-hunter`, `bmad-review-adversarial`, `bmad-knowledge-curation`
- **Conhecimento — fatos do Explant, ≤ 40 linhas:** `kb-product`, `kb-architecture`, `kb-python-lambda`, `kb-frontend-js`, `kb-api-contract`, `kb-region-catalog`, `kb-nasa-power`, `kb-aquacrop`, `kb-scoring`, `kb-farm-game`, `kb-deploy`, `kb-testing`, `kb-security`, `kb-messaging`, `kb-services`, `kb-weather-sources`

Do BMAD **não** entram PRD em documento, epics/stories, sprint planning, dev-story nem correct-course: o OpenSpec cobre esses passos (proposal+specs, tasks, apply, update-change).

## Mapa de contexto

### Capability → kb

| Capability | kb |
|---|---|
| region-catalog | `kb-region-catalog`, `kb-api-contract` |
| climate-data | `kb-nasa-power`, `kb-python-lambda` |
| crop-simulation | `kb-aquacrop`, `kb-python-lambda` |
| simulation-api | `kb-api-contract`, `kb-python-lambda` |
| lambda-deployment | `kb-deploy` |
| cors-proxy | `kb-deploy` |
| simulation-client | `kb-frontend-js`, `kb-api-contract` |
| sustainability-score | `kb-scoring`, `kb-frontend-js` |
| player-progress | `kb-scoring`, `kb-frontend-js` |
| audio-feedback | `kb-frontend-js` |
| farm-game | `kb-farm-game`, `kb-frontend-js` |
| local-orchestration | `kb-services`, `kb-security` |
| messaging-backbone | `kb-messaging` |
| read-projection | `kb-messaging`, `kb-services` |
| api-gateway | `kb-services`, `kb-security` |
| weather-ingestion | `kb-weather-sources`, `kb-messaging`, `kb-services` |
| weather-query | `kb-services`, `kb-security` |
| climate-series | `kb-nasa-power`, `kb-messaging`, `kb-services` |
| simulation-saga | `kb-aquacrop`, `kb-messaging`, `kb-services` |

Acréscimos: área `[backend]` → `+kb-python-lambda` (em `services/`: `+kb-services`); área `[frontend]` → `+kb-frontend-js`; entrada externa, CORS ou deploy → `+kb-security`; tarefa de teste → `+kb-testing`; decisão que cruza camadas → `+kb-architecture`; decisão de produto → `+kb-product`.

### Tipo de tarefa → agente + lentes

| Tarefa | Quem | Lentes |
|---|---|---|
| ideação / explorar | sessão (`openspec-explore`) ou `analyst` | `bmad-elicitation` (técnicas, se quiser profundidade) |
| pesquisa | `analyst` | `bmad-research` |
| visão de produto / roadmap | `pm` | `bmad-product-brief`, `bmad-initiative-breakdown` |
| proposal + specs | sessão (`openspec-propose`); UI → `ux-designer` | rules do `config.yaml`; UI → `bmad-ux-design` |
| design.md | sessão; cruza camadas → `architect` | `bmad-architecture` |
| gate antes do apply | sessão ou `architect` | `bmad-readiness-check` |
| implementação | `backend` / `frontend` | — (só `kb-*` do mapa) |
| testes | `test-architect` | `bmad-tea-*` conforme o momento |
| revisão | `reviewer` (+`kb-security`) | `bmad-review-edge-case-hunter`, `bmad-review-adversarial` |
| última tarefa da change (antes do archive) | `knowledge-curator` | `bmad-knowledge-curation` (`retro`) |
