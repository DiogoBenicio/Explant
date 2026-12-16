# Proposal

## Why

Os dados horários coletados só têm valor se puderem ser consultados. Esta change deixa prontas no gateway as rotas de fontes, estações e observações, lendo a projeção (CQRS) do `explant-database`. Com isso, o front, a futura série climática e parceiros acessam a base sem depender das APIs externas.

## What Changes

**Must**
- `GET /api/sources`: fontes que já publicaram saúde, com habilitação e status.
- `GET /api/stations`: estações paginadas, com filtro por fonte e UF.
- `GET /api/stations/nearest`: estações próximas de uma coordenada, com distância em km.
- `GET /api/observations`: série horária de uma estação num intervalo de até 31 dias, com `qualidade` e `completa` de cada hora.
- `GET /api/observations/latest`: última hora de cada estação, filtrável por fonte, UF ou raio.
- Validação de parâmetros com erros 400 previsíveis, e `atualizado_em` em toda resposta.
- `explant_shared/geo.py`: fragmento SQL de busca por raio (caixa + haversine), reutilizado pela change 5.

**Should**
- p95 abaixo de 300 ms nas consultas típicas.

**Could**
- Documentação OpenAPI em `/api/docs`, habilitada só com `EXPLANT_API_DOCS=true`.

Não altera o contrato público da API de simulação (simulation-api): estas são rotas novas, no gateway.

## Capabilities

### New Capabilities
- `weather-query`: consulta HTTP de fontes, estações e observações horárias a partir da projeção.

### Modified Capabilities

Nenhuma.

## Impact

- Muda: `services/explant-gateway-api/` (rotas e consultas somente leitura); `services/explant-shared/explant_shared/geo.py` (novo); migração `0004` do projector, só com índices em `leitura.estacao`. O código do projector (handlers) não muda.
- Config: `EXPLANT_API_DOCS` no `.env.example` e no compose do gateway.
- Docs: README com as rotas.
- Depende de `add-weather-ingestion-alerta-rio` (tabelas `leitura.estacao`, `observacao_horaria` e `fonte_saude`, migração `0003`), que precisa estar arquivada antes do apply.

## Fora de escopo

- Autenticação e cotas por cliente (só o limite por IP da borda).
- Agregação diária e ET0 (change 5).
- Deduplicação entre fontes da mesma estação física (tratada nas changes de fonte).
- Retenção de `leitura.observacao_horaria` (decisão adiada, ver riscos no design).

## Métrica de sucesso

Com 12 meses de dados projetados, `GET /api/observations` de 31 dias de uma estação responde em menos de 300 ms no p95 (100 chamadas locais direto no gateway).
