# Proposal

## Why

O Explant precisa de uma base própria e confiável de clima recente, sem depender de APIs externas a cada consulta. A coleta contínua das estações governamentais é o coração disso. Esta change constrói o núcleo de coleta (agendamento, limite de taxa, normalização horária, idempotência e publicação) e o valida de ponta a ponta com a fonte mais simples, o Alerta Rio: XML público, sem credencial.

## What Changes

**Must**
- `explant-weather-worker` e `explant-weather-db` saem do profile `pendente` e passam a subir no compose.
- Núcleo de coleta reutilizável pelas próximas fontes:
  - agendamento por fonte;
  - limite de requisições por host, `Retry-After`, backoff com jitter e circuit breaker;
  - janela sobreposta e upsert idempotente;
  - modelo canônico de observação **horária** com unidades explícitas;
  - faixas físicas;
  - credenciais ausentes desligam a fonte sem erro.
- Publicação via outbox de `weather.station.discovered`, `weather.observation.collected` (lotes ≤ 500) e `weather.source.health`, com os contratos v1 desses três eventos em `explant_shared.contratos`.
- Fonte **Alerta Rio** (pluviométricas e meteorológicas do município do Rio).
- O projector passa a projetar estações, observações e saúde das fontes no `explant-database`.

**Should**
- Retenção configurável no `explant-weather-db` (padrão 730 dias) com descarte por partição mensal.

**Could**
- Nada.

Não altera o contrato público da API (simulation-api).

## Capabilities

### New Capabilities
- `weather-ingestion`: coleta contínua, normalização horária, limites de taxa, idempotência, saúde e publicação das observações das fontes; cada fonte é um requisito próprio.

### Modified Capabilities
- `read-projection`: passa a projetar estações, observações horárias e saúde das fontes (capability criada em `add-async-backbone`).

## Impact

- Novo: `services/explant-weather-worker/` e migrações do `explant-weather-db`. Muda: o compose (2 containers saem do profile `pendente`), o projector e `services/explant-shared` (contratos `weather.*`).
- Dependências: httpx, aiolimiter, tenacity, APScheduler, defusedxml.
- Docs e agentes: README, `config.yaml`, mapa do CLAUDE.md e a nova `kb-weather-sources`.
- Depende de `add-async-backbone`.

## Fora de escopo

- Demais fontes (changes 4a–4e) e rotas de consulta (change 3).
- Controle de qualidade entre estações vizinhas, previsão e alertas.
- Série diária e ET0 (change 5).

## Métrica de sucesso

Com o compose de pé por 2 h (verificação integrada da tarefa 5.1):
- toda hora fechada de cada estação do Alerta Rio com dado na origem aparece no `explant-database` em até 5 min após a coleta;
- nenhuma resposta 429 da origem;
- nenhuma linha duplicada por (fonte, estação, hora).
