# Proposal

## Why

A FUNCEME cobre o semiárido cearense, região crítica para seca e irrigação, e repassa dados horários de estações de outras instituições (INMET, CIIAGRO, INEMA-BA). A API é pública, mas não documentada.

## What Changes

**Must**
- Adaptador da fonte **FUNCEME**: descoberta de estações por instituição e dados horários de temperatura, umidade, pressão e chuva.
- Registro da instituição de origem de cada estação, e opção de ignorar instituições já coletadas por outra fonte (`FUNCEME_SKIP_INSTITUICOES`).
- Varredura com orçamento e cursor do núcleo (`extend-weather-core-sources`) e validação de contrato estrita no próprio adaptador.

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

- Novo adaptador `services/explant-weather-worker/app/fontes/funceme.py`, com modelos pydantic estritos locais. Variáveis já no `.env.example` (`FUNCEME_*`); a change acrescenta `FUNCEME_ENABLED`, `FUNCEME_CRON`, `FUNCEME_RATE_POR_S`, `FUNCEME_ORCAMENTO_S` e `FUNCEME_SKIP_INSTITUICOES` (e `FUNCEME_JANELA_HORAS`, se a tarefa 1.2 precisar) sob a âncora `# --- FUNCEME` do compose.
- Depende de `extend-weather-core-sources` (cursor, prazo e orçamento, erro por item, degradação), que depende de `add-weather-ingestion-alerta-rio` arquivada. Fase 1 em paralelo às outras fontes. Não reimplementa a validação de contrato do SIBH nem a equivalência do INMET: a equivalência vale para as estações da FUNCEME porque ela é a última no merge.

## Fora de escopo

- Postos de chuva diários da rede de voluntários e previsão sazonal.

## Métrica de sucesso

Em 24 h, as estações das instituições não ignoradas têm horas projetadas, sem execução acima de `FUNCEME_ORCAMENTO_S`.
