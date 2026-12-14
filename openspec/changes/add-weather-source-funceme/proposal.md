# Proposal

## Why

A FUNCEME cobre o semiárido cearense, região crítica para seca e irrigação, e repassa dados horários de estações de outras instituições (INMET, CIIAGRO, INEMA-BA). A API é pública, mas não documentada.

## What Changes

**Must**
- Adaptador da fonte **FUNCEME**: descoberta de estações por instituição e dados horários de temperatura, umidade, pressão e chuva.
- Registro da instituição de origem de cada estação, e opção de ignorar instituições já coletadas por outra fonte (`FUNCEME_SKIP_INSTITUICOES`).
- Varredura com orçamento e cursor (como a ANA) e validação de contrato (núcleo da change SIBH, ou criada aqui se a SIBH ainda não estiver arquivada).

**Should**
- Catálogo de reserva de 7 dias.

**Could**
- Nada.

Não altera o contrato público da API (simulation-api).

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `weather-ingestion`: novo requisito da fonte FUNCEME.

## Impact

- Novo adaptador em `services/explant-weather-worker/`. Variáveis já no `.env.example` (`FUNCEME_*`).
- Depende de `add-weather-ingestion-alerta-rio`. Aproveita, se já arquivados, a validação de contrato (SIBH) e a equivalência (INMET).

## Fora de escopo

- Postos de chuva diários da rede de voluntários e previsão sazonal.

## Métrica de sucesso

Em 24 h, as estações das instituições não ignoradas têm horas projetadas, sem execução acima de `FUNCEME_ORCAMENTO_S`.
