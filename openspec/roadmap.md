# Roadmap de changes

Uma seção por iniciativa. Cada linha é uma change do OpenSpec. `status` ∈ `planejada`, `proposta`, `em andamento`, `arquivada`; atualizar ao propor e ao arquivar cada change.

## Explant assíncrono por microserviços — objetivo · métrica

**Objetivo:** transformar o Explant num conjunto de microserviços Python que se comunicam só por mensageria (RabbitMQ), começando por uma base própria de dados climáticos horários das estações governamentais, como complemento desacoplado do código atual (Lambda + `explant-web/`), pronto para acoplar depois.

**Métrica:**
- uma observação horária publicada por uma fonte aparece no `explant-database` em até 5 min após a coleta, sem respostas 429 das fontes e sem duplicatas;
- uma simulação pedida ao gateway responde `202` imediatamente e o resultado chega ao navegador por SSE.

**Decisões já tomadas:** saga orquestrada para a simulação; push por SSE; leituras por CQRS (projeção no `explant-database`, sem RPC pela fila); outbox em quem publica e inbox (idempotência) em quem consome; nomes `explant-<nome>-<tipo>` com tipo ∈ api, worker, db, broker, proxy, web; gateway em FastAPI (Strapi fica para um futuro `explant-cms-api`); nginx na borda; tudo em `docker compose`, sem nuvem por enquanto.

| # | change | resultado esperado | depende de | MoSCoW | status |
|---|---|---|---|---|---|
| 1 | `add-async-backbone` | `docker compose up` sobe `explant-proxy-nginx`, `explant-gateway-api`, `explant-mensageria-broker`, `explant-database` e `explant-projector-worker`; um evento de teste publicado pelo gateway (via outbox) chega à projeção (via inbox) e é lido em `/api/health/pipeline`. Envelope versionado, DLQ e retry com atraso. | — | Must | arquivada |
| 2 | `add-weather-ingestion-alerta-rio` | `explant-weather-worker` + `explant-weather-db` coletam o Alerta Rio de forma contínua com agendamento por fonte, limite por host, backoff, janela sobreposta e upsert idempotente; as observações chegam ao `explant-database` pelo projector. | 1 | Must | arquivada |
| 3 | `add-weather-query-api` | Rotas do gateway lendo a projeção: `/api/sources`, `/api/stations`, `/api/stations/nearest`, `/api/observations`, `/api/observations/latest`. | 2 | Must | implementada, verificação pendente (3.1) |
| 4.0 | `extend-weather-core-sources` | Núcleo do weather-worker pronto para as fontes: registro por módulo, contexto da fonte (cursor persistido, memória do processo, prazo, degradação), POST e cabeçalhos, janela e orçamento por fonte, erro por item, teto por fonte e âncoras no compose; o Alerta Rio segue sem regressão. | 2 (arquivada) | Must | implementada, verificação pendente |
| 4a | `add-weather-source-ana` | Conector ANA (telemetria) no modelo canônico. | 4.0 | Must | implementada, verificação integrada pendente |
| 4b | `add-weather-source-cemaden` | Conector CEMADEN (PED, token temporário renovado sozinho). | 4.0 | Must | implementada, verificação integrada pendente |
| 4c | `add-weather-source-inmet` | Conector INMET (estações automáticas, token) e parceria INMET/Alerta Rio, com deduplicação contra a fonte Alerta Rio. | 4.0 | Must | implementada, verificação integrada pendente |
| 4d | `add-weather-source-sibh` | Conector SIBH (SP), API sem documentação pública, com teste de contrato. | 4.0 | Should | implementada, verificação integrada pendente |
| 4e | `add-weather-source-funceme` | Conector FUNCEME (CE), API sem documentação pública, com teste de contrato. | 4.0 | Should | implementada, verificação integrada pendente |
| 5 | `add-climate-daily-series` | `explant-climate-worker` responde ao comando `climate.series.build` com série diária e ET0 por ponto (estações próximas e NASA POWER como fallback) e publica `climate.series.ready`. | 2, 3 (índice `estacao (lat, lon)` e `geo.py`; melhor com 4a–4c) | Should | arquivada |
| 6 | `add-async-simulation-saga` | `explant-simulation-worker` (AquaCrop atual) orquestra a saga; `POST /api/simulations` → `202 {id}`; `GET /api/simulations/{id}/events` entrega o resultado por SSE; timeout e falha da saga explicados ao cliente. | 1, 5, código de `harden-simulation-api-validation` em `proj-lambda/` | Should | arquivada |
| 7 | `switch-client-to-async-simulation` | `explant-web` servido pelo nginx usa `202` + SSE em vez da Lambda; o proxy CORS local deixa de ser necessário. Primeiro acoplamento ao Explant original. | 6, `fix-client-error-handling` arquivada | Could | implementada, verificação na página pendente |

**Orquestração:** um único `docker-compose.yml` na raiz declara os 9 containers desde a change 1; os ainda não implementados ficam no profile `pendente` e cada change tira o seu de lá. Todas as variáveis estão em `.env.example` (versionado) e `.env` (local, fora do git, com senhas internas geradas e chaves das fontes vazias).

**Paralelismo:** 3 e 4.0 correm em paralelo depois da 2 (arquivada); 4a–4e dependem da 4.0 e são independentes entre si. A 5 pode começar com o Alerta Rio e ganha qualidade com cada fonte nova.

**Fases das fontes (4.0, 4a–4e):**
- **Fase 0 (serial):** 4.0 aplicada e mergeada em `develop`.
- **Fase 1 (paralela, um worktree por fonte):** cada change toca só `app/fontes/<fonte>.py`, os próprios testes e fixtures, o seu bloco sob `# --- <FONTE>` no compose e a pasta da change. A 4c é também dona de `app/persistencia.py` (equivalência). Ninguém sobe o compose no worktree (nomes e portas fixos).
- **Fase 2 (serial em `develop`, sessão principal):**
  1. Merges na ordem 4d SIBH → 4b CEMADEN → 4c INMET → 4a ANA → 4e FUNCEME.
  2. Uma verificação integrada única de ~3 h com as cinco fontes, no lugar das verificações por change.
  3. Por change, nessa ordem: README, roadmap, retro da `kb-weather-sources` e archive.

**Fora desta iniciativa (Won't agora):** desligar a Lambda e o proxy CORS (depois da 7, numa change própria), alertas e notificações, Strapi/`explant-cms-api`, implantação em nuvem.

**Riscos que atravessam várias fatias:**
- Credenciais: só CEMADEN (`CEMADEN_EMAIL`/`CEMADEN_PASSWORD`) e INMET (`INMET_TOKEN`) exigem chave; ANA, SIBH, FUNCEME e Alerta Rio são públicas. Sem chave, a fonte fica `sem_credencial` e as demais seguem.
- A FUNCEME repassa estações do INMET e o SIBH repassa CEMADEN/ANA/INMET → listas de exclusão (`FUNCEME_SKIP_INSTITUICOES`, `SIBH_SKIP_OWNERS`) e equivalência por distância (change 4c).
- "Parceria INMET e Alerta Rio" sem endpoint definido → esclarecer antes da 4c.
- SIBH e FUNCEME sem API documentada → podem quebrar sem aviso; teste de contrato e alarme de saúde por fonte.
- Consistência eventual do CQRS → cenários das specs devem tolerar atraso da projeção.
- Sem suíte de testes no projeto → a 1 define o framework de testes dos serviços Python (lente `bmad-tea-automate`).
- Sistema de agentes não conhece os serviços novos → a 1 inclui `knowledge-curator` em modo `bootstrap` para criar as `kb-*` (mensageria, serviços) e as linhas do mapa no CLAUDE.md e no `config.yaml`.

## Verificações longas pendentes

Anotadas para rodar depois, sem travar a implementação:

- `extend-weather-core-sources` 2.1: 1 h de compose só com o Alerta Rio (horas projetadas, saúde `ok`, cursor `{}`, duração em `coleta_ok`).
- Fontes 4a–4e, Fase 2: verificação integrada única de ~3 h com as cinco fontes (CEMADEN e INMET só com credencial; sem ela, registrar `sem_credencial`). INMET 1.1 e 2.3 dependem do `INMET_TOKEN`.
- `add-weather-query-api` 3.1: carga de 12 meses sintéticos e p95 ≤ 300 ms.
