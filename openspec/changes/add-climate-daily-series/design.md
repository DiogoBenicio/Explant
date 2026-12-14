# Design

## Context

Ver proposal.md — Why. O worker consome comandos da fila `climate.commands` e publica eventos via outbox (base de `add-async-backbone`). Os dados de estação vêm da projeção `leitura` (change 2), lidos com o papel `explant_climate`. A referência de cálculo é `buscar_dados_nasa_power` em `proj-lambda/lambda_function.py` (parâmetros, -999, Hargreaves).

## Goals / Non-Goals

**Goals:** equivalência exata com a Lambda quando só há NASA POWER; origem auditável por variável.

**Non-Goals:** interpolação espacial sofisticada.

## Decisions

1. **Leitura da projeção, não do weather-db**: o weather-db pertence ao weather. Ler a projeção (CQRS) mantém a regra "nenhum serviço lê banco alheio". O atraso da projeção (segundos) é irrelevante para série diária.
2. **Dia civil UTC−3** para agregar as estações. Na NASA POWER, `time-standard=LST` (hora solar local), que é o mais próximo disponível. A diferença de ±1 h na borda do dia é aceita e fica registrada nos riscos.
3. **Agregação diária por estação** em SQL: `max`/`min` de `temperatura_c`, `sum` de `chuva_mm` e `radiacao_mj_m2`, `count` de horas válidas por variável. Depois, a média entre as estações que atingem a cobertura.
4. **Raio** com o mesmo método da change 3 (caixa + haversine), reutilizado como função SQL comum.
5. **NASA POWER** chamada uma vez por comando para o intervalo inteiro, só quando algum dia ou variável precisar, com timeout de `NASA_POWER_TIMEOUT_S`. Cache na tabela `climate.nasa_cache (lat_r, lon_r, data, valores jsonb, obtido_em)`.
6. **Tamanho do evento**: 400 dias × ~10 campos cabe com folga numa mensagem (< 200 KB); não há necessidade de armazenamento externo.
7. **Idempotência**: inbox pelo `message_id` do comando; a resposta repetida não é republicada.

## Risks / Trade-offs

- [Média simples entre estações distorce em relevo acidentado] → raio padrão conservador de 30 km; IDW fica para uma change futura.
- [Estações têm pouco histórico (só desde o início da coleta)] → para safras passadas, quase tudo virá da NASA; isso é esperado e a origem mostra.
- [Diferença de borda do dia entre estação (UTC−3) e NASA (LST)] → documentado; impacto pequeno em totais diários.
