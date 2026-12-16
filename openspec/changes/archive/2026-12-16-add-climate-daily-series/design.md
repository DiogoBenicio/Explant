# Design

## Context

Ver proposal.md — Why. O worker consome comandos da fila `climate.commands` e publica eventos via outbox (base de `add-async-backbone`). Os dados de estação vêm da projeção `leitura` (change 2), lidos com o papel `explant_climate`, que tem `SELECT` em `leitura` por default privileges e `search_path = climate` (por isso lê `leitura.*` qualificado). O schema `climate` já existe no init, com dono `explant_climate`. A referência de cálculo é `buscar_dados_nasa_power` em `proj-lambda/lambda_function.py`: parâmetros `T2M_MAX,T2M_MIN,PRECTOTCORR,ALLSKY_SFC_SW_DWN`, `community=AG`, sem `time-standard`, -999 como ausente e Hargreaves com Tmédia = (Tmax+Tmin)/2.

O consumidor base (`explant_shared/consumidor.py`) roda o handler dentro da transação que grava a inbox. Exceção no handler leva a retentativas (5s, 30s, 5m) e depois à DLQ. O relay deixa pendente o evento sem fila ligada e loga `relay_sem_rota` a cada ciclo.

## Goals / Non-Goals

**Goals:** equivalência exata com a Lambda quando só há NASA POWER; origem auditável por variável; resposta (ready ou failed) dentro do timeout da saga.

**Non-Goals:** interpolação espacial sofisticada.

## Decisions

1. **Leitura da projeção, não do weather-db**: o weather-db pertence ao weather. Ler a projeção (CQRS) mantém a regra "nenhum serviço lê banco alheio". O atraso da projeção (segundos) é irrelevante para série diária. O compose do climate-worker não recebe `WEATHER_DATABASE_DSN` nem depende do `explant-weather-db`.
2. **Dia civil UTC−3** para agregar as estações: o dia D local é `hora_utc ∈ [D 03:00Z, D+1 03:00Z)` (`hora_utc` é a hora de início). Na NASA POWER, usamos exatamente os parâmetros da Lambda (`community=AG`, sem `time-standard`), para garantir a equivalência. A base de tempo da NASA fica nos riscos.
3. **Agregação diária por estação** em SQL: hora válida = `completa AND qualidade = 'ok' AND <variável> IS NOT NULL`. `max`/`min` de `temperatura_c`, `sum` de `chuva_mm` e `radiacao_mj_m2`, e `count` de horas válidas por variável. Depois, a média entre as estações que atingem a cobertura. Tmédia da ET0 = (Tmax+Tmin)/2, igual à Lambda. **Radiação**: a cobertura de `rs` pela estação exige `CLIMATE_COBERTURA_MIN_HORAS` horas com valor não nulo, e zero à noite conta como valor. Estação que grava nulo à noite não fecha a cobertura, e o `rs` daquele dia vem da NASA. **Dia fechado**: `fim` precisa ser anterior ao dia corrente de Brasília (o dia corrente nunca tem as 24 horas) e `inicio` não pode ser anterior a 1981-01-01 (início da NASA POWER); fora disso, `parametros_invalidos`. **Dado incoerente**: valor não finito (NaN/Inf) ou Tmax < Tmin no dia fundido (a raiz de `Tmax − Tmin` não é real) deixa o dia ausente, e a série falha com `clima_indisponivel` listando o dia (a Lambda produziria número complexo ou erro).
4. **Raio** com o fragmento SQL de caixa + haversine de `explant_shared/geo.py`, criado pela change 3 e usado também pelo gateway. Depende do índice `estacao (lat, lon)` da change 3.
5. **NASA POWER** chamada uma vez por comando, para o intervalo inteiro, só quando algum dia ou variável precisar, com timeout de `NASA_POWER_TIMEOUT_S` e a coordenada do comando arredondada a 4 casas. Cache na tabela `climate.nasa_cache (lat, lon, data, valores jsonb, obtido_em)`, PK `(lat, lon, data)`, pela coordenada exata (4 casas; `-0.0` vira `0.0`). Só dias completos entram. O valor obtido até 90 dias depois do dia é provisório e vale 24 h; só o obtido depois disso (`obtido_em > data + 90 dias`) não expira. Alternativa descartada: chave arredondada a 0,5°. A grade MERRA-2 é 0,5° × 0,625°, então o ponto arredondado pode cair noutra célula. A região 1 (-18.9186, -48.2772) iria para (-19.0, -48.5), que é a célula de centro -48.75, e não a de -48.125, e a equivalência com a Lambda quebraria.
6. **Tamanho do evento**: 400 dias × ~10 campos cabe com folga numa mensagem (< 200 KB); não há necessidade de armazenamento externo. O contrato limita `dias` a 400 itens.
7. **Idempotência**: inbox `(message_id, consumidor)` com consumidor `climate.commands`; a resposta repetida não é republicada. Topologia: `Fila("climate.commands", exchange="commands", chaves=("climate.series.build",))`. Limpeza diária de inbox e outbox pelo `executar_diario` compartilhado.
8. **Falha como resultado**: timeout ou erro da NASA POWER, e -999 em dia sem estação, não são exceção. O handler grava `climate.series.failed` na outbox e retorna, sem retentativa do broker, para que a saga (timeout de 180 s na change 6) sempre receba resposta. Só erro de infraestrutura (banco, broker) levanta exceção e segue retentativa e DLQ. A chamada à NASA acontece dentro da transação do consumidor (prefetch 1; o pool comporta a concorrência). Alternativa descartada: retentar a NASA pelo broker antes do failed, que passa de 180 s e termina na DLQ sem resposta à saga. Com a NASA fora, `datas_ausentes` lista só os dias que ficaram sem dado (o que estações e cache cobriram não entra). **Exceção deliberada**: payload que não passa no schema do contrato (campo faltando ou extra, tipo errado, data malformada) vai direto à DLQ pelo consumidor base, sem `failed`; a saga da change 6 cai no próprio timeout. Não há como responder: sem payload válido nem `correlation_id` confiável do contrato, e o consumidor não muda nesta change.

## Risks / Trade-offs

- [Média simples entre estações distorce em relevo acidentado] → raio padrão conservador de 30 km; IDW fica para uma change futura.
- [Estações têm pouco histórico (só desde o início da coleta)] → para safras passadas, quase tudo virá da NASA; isso é esperado e a origem mostra.
- [Diferença de borda do dia entre estação (UTC−3) e NASA] → documentado; impacto pequeno em totais diários.
- [Lacuna: o padrão de `time-standard` do endpoint diário da NASA POWER não foi confirmado] → mantemos os parâmetros da Lambda (sem `time-standard`), então a equivalência não depende disso; a base de tempo real da NASA fica a confirmar antes de interpretar a diferença de borda.
- [`climate.series.*` sem fila ligada até a change 6: o relay mantém o evento pendente e loga `relay_sem_rota` a cada ciclo] → ninguém envia comandos antes da change 6; os testes ligam uma fila própria a `climate.series.#` antes de publicar o comando.
- [Chamada à NASA (até 30 s) segura uma transação e uma conexão] → prefetch 1 por consumidor e timeout de `NASA_POWER_TIMEOUT_S`.
- [Comando com mais de 4 casas decimais difere da Lambda em até ~11 m] → irrelevante para a grade da NASA; as regiões do catálogo já têm 4 casas.
- [Estação que grava radiação nula à noite nunca cobre `rs`] → cai na NASA, e a origem mostra (D3).
- [Soma de chuva e radiação com 20 a 23 horas válidas subestima o total do dia: a tolerância de D3 não completa as horas que faltam] → viés para baixo aceito; a cobertura mínima é configurável (`CLIMATE_COBERTURA_MIN_HORAS`, até 24) e a origem mostra o número de estações, não as horas; correção (escalonar ou exigir 24 h) fica para uma change futura.
- [`climate.nasa_cache` cresce sem limite: sem limpeza] → o volume é pequeno (uma linha por ponto e dia); a limpeza (por exemplo, valores provisórios vencidos) fica para depois.
- [Dado provisório da NASA (até 90 dias) pode mudar] → vale 24 h no cache; o consolidado não expira.
