# Proposal

## Why

O SIBH (SP Águas) concentra os postos pluviométricos e fluviométricos do estado de São Paulo, polo agrícola importante. A API é pública, mas não documentada, e republica estações de outras redes. Por isso a coleta precisa evitar duplicatas e detectar quebra de contrato.

## What Changes

**Must**
- Adaptador da fonte **SIBH**: postos pluviométricos (chuva de 10 min → hora) e fluviométricos (nível).
- Ignorar estações de donos já coletados por outras fontes (`SIBH_SKIP_OWNERS`, padrão `CEMADEN,ANA,INMET`).
- Detecção de quebra de contrato: resposta fora do formato esperado → saúde `falha` com motivo "contrato", sem gravar nada daquela resposta.

**Should**
- Consultas em lotes de até 10 estações, limite aceito pela API.

**Could**
- Nada.

Não altera o contrato público da API (simulation-api).

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `weather-ingestion`: novos requisitos da fonte SIBH e da detecção de quebra de contrato em fontes não documentadas.

## Impact

- Novo adaptador em `services/explant-weather-worker/`. Variáveis já no `.env.example` (`SIBH_*`).
- Depende de `add-weather-ingestion-alerta-rio`.

## Fora de escopo

- Piezômetros e dados históricos do SIBH.
- Acordo formal com o órgão (recomendado, mas fora do código).

## Métrica de sucesso

Em 24 h, os postos do SIBH de donos não ignorados têm chuva horária projetada, sem nenhuma estação de CEMADEN, ANA ou INMET duplicada pela fonte SIBH.
