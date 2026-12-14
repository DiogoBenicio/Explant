# Proposal

## Why

O AquaCrop precisa de uma série **diária** (Tmax, Tmin, chuva e ET0) por ponto, e hoje ela vem só da NASA POWER, em grade de ~50 km. Com a base horária das estações, dá para montar essa série com dado local quando houver estação próxima e cair na NASA POWER quando não houver. É o elo entre a coleta (changes 2 a 4) e a simulação assíncrona (change 6).

## What Changes

**Must**
- `explant-climate-worker` sai do profile `pendente`.
- Comando `climate.series.build` (ponto e intervalo) → evento `climate.series.ready` com um registro por dia, ou `climate.series.failed` com motivo.
- Fusão por dia e por variável: média das estações num raio (`CLIMATE_RAIO_KM`, padrão 30) com cobertura mínima de horas (`CLIMATE_COBERTURA_MIN_HORAS`, padrão 20 de 24); senão, NASA POWER. A origem fica registrada por variável e por dia.
- ET0 pela mesma fórmula de Hargreaves da spec `climate-data`, para que o resultado seja comparável ao da Lambda.

**Should**
- Cache das respostas da NASA POWER no schema `climate`, evitando consultas repetidas.

**Could**
- Nada.

Não altera o contrato público da API (simulation-api); a Lambda continua usando a NASA POWER diretamente.

## Capabilities

### New Capabilities
- `climate-series`: montagem da série climática diária por ponto, a partir das estações e da NASA POWER, sob demanda por comando.

### Modified Capabilities

Nenhuma.

## Impact

- Novo: `services/explant-climate-worker/` e schema `climate` (cache, outbox, inbox) no `explant-database`. Lê `leitura.observacao_horaria` e `leitura.estacao` com o papel `explant_climate`.
- Depende de `add-weather-ingestion-alerta-rio`; a qualidade cresce com cada fonte arquivada (4a–4e).

## Fora de escopo

- Interpolação ponderada (IDW/krigagem) e correção de viés entre estação e grade.
- ET0 Penman-Monteith (exigiria radiação, vento e umidade em todas as estações).
- Previsão do tempo.

## Métrica de sucesso

Para um ponto sem estação no raio, a série é idêntica à que a Lambda montaria (mesmos dias e mesma ET0, com diferença ≤ 0,01 mm). Para um ponto com estações, cada dia informa a origem de cada variável.
