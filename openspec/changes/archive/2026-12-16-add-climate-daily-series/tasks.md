# Tasks

## 1. Base do serviço

- [x] 1.1 [backend] Contratos v1 em `explant_shared/contratos.py`: `climate.series.build` (`latitude`, `longitude`, `inicio`, `fim`), `climate.series.ready` (`dias` com `max_length=400`) e `climate.series.failed` (`motivo` `Literal["parametros_invalidos","clima_indisponivel"]`, `datas_ausentes: list[date]`) (D6); verificar com testes em `services/explant-shared/tests`
- [x] 1.2 [backend] Tirar `explant-climate-worker` do profile `pendente`, sem `WEATHER_DATABASE_DSN` e sem dependência de `explant-weather-db` (D1), com `target: ${EXPLANT_BUILD_TARGET:-runtime}`, `image: explant-climate-worker:${EXPLANT_BUILD_TARGET:-local}` e lista explícita de variáveis. Alembic próprio no schema `climate` existente (outbox, `ddl_inbox('climate')`, `nasa_cache` com PK `(lat, lon, data)`), consumidor de `Fila("climate.commands", exchange="commands", chaves=("climate.series.build",))`, limpeza diária com `executar_diario(sm, "climate", outbox=True, inbox=True)` e heartbeat como o projector (D7); verificar com o serviço saudável no compose e o teste do cenário "Série montada" (NASA simulada, fila de teste ligada a `climate.series.#`)

## 2. Cálculo

- [x] 2.1 [backend] Cliente NASA POWER com os parâmetros da Lambda (sem `time-standard`, D2), coordenada com 4 casas, timeout, -999 e cache pela coordenada exata e dia (D5); verificar com testes dos cenários "NASA com dia ausente" e "Pedido repetido"
- [x] 2.2 [backend] Agregação diária das estações (dia UTC−3, hora válida e cobertura de radiação conforme D3), raio via `explant_shared/geo.py` (D4) e fusão por variável; verificar com testes dos cenários "Origem mista", "Estação com dia incompleto", "Radiação nula à noite" e "Sem estação no raio"
- [x] 2.3 [backend] ET0 de Hargreaves com Tmédia = (Tmax+Tmin)/2, validação de parâmetros e falhas como resultado (failed na outbox, sem exceção, D8); verificar com testes dos cenários "Dia de exemplo", "Intervalo invertido" e "NASA fora e dia sem estação"

## 3. Verificação e documentação

- [x] 3.1 [testes] Teste de equivalência, offline e determinístico: uma resposta da NASA gravada (fixture) para a região 1, de 2024-10-15 a 2025-03-15, alimenta `buscar_dados_nasa_power` rodada localmente e o worker sem estação no raio; comparar as séries (diferença de ET0 ≤ 0,01 mm em todos os dias); registrar o resultado no fim deste arquivo
- [x] 3.2 [docs] README (série climática e variáveis `CLIMATE_*` e `NASA_POWER_TIMEOUT_S`); verificar conferindo as variáveis com o compose. A linha `climate-series` do mapa do CLAUDE.md e do `config.yaml` já existe; ajustar no retro (4.1), se preciso

## 4. Atualizar micro skills

- [x] 4.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Resultado da 3.1 (equivalência com a Lambda)
- Teste: `services/explant-climate-worker/tests/test_equivalencia_lambda.py` (4 testes); fixture `tests/fixtures/nasa_regiao1_2024-10-15_2025-03-15.json` (uma chamada real à NASA POWER com os parâmetros exatos da Lambda; 152 dias, nenhum -999, Tmax >= Tmin em todos).
- Lado da Lambda: roda no container de teste do climate-worker, importando `proj-lambda/lambda_function.py` (volume somente leitura via `LAMBDA_DIR`). A imagem não tem `requests`, `pandas` nem `aquacrop` e não se adicionou dependência: o módulo é carregado com stubs mínimos dessas três (`DataFrame` vira dict), e `requests.get` devolve a fixture. Prova parse, ordem dos valores e expressão de ET0, que são Python puro.
- Comparação dia a dia (152 dias): data, tmax, tmin e chuva (tolerância 1e-9) e ET0 (<= 0,01 mm, tolerância da spec); `rs` contra o valor bruto da fixture (a Lambda não o devolve no DataFrame). Mais: parâmetros e URL da consulta do worker (via respx) iguais aos da chamada da Lambda, timeout 30.
- Resultado: 4 passed; diferença máxima de ET0 medida = 0,0 (mesma expressão e ordem de operações); ET0 entre 0,55 e 4,64 mm/dia. Suíte do climate sem `integracao`: 48 passed, 2 skipped.
- Comando (raiz do repo; exporte antes `SIBH_ENABLED=false FUNCEME_ENABLED=false ANA_ENABLED=false CEMADEN_ENABLED=false INMET_ENABLED=false`): `EXPLANT_BUILD_TARGET=teste docker compose run --rm --no-deps --user "$(id -u):$(id -g)" -v "$PWD/proj-lambda:/lambda:ro" -e LAMBDA_DIR=/lambda explant-climate-worker pytest -p no:cacheprovider tests/test_equivalencia_lambda.py`. Sem `LAMBDA_DIR` o teste procura `proj-lambda/` na raiz do repositório (fora do container, exige `requests`/`pandas` reais ou não: os stubs valem sempre). A imagem copia `tests/` no build: reconstrua (`--build`) ou monte `tests/` para ver testes novos.

## Lacunas de contexto
- Decisões da implementação: -999 da NASA só derruba o dia se a variável não vier de estação; Tmax < Tmin entra em `datas_ausentes` com `clima_indisponivel`; com a NASA fora, `datas_ausentes` lista só os dias que dependiam dela; dias com -999 não entram no cache.
- Armadilhas: o papel do serviço não cria schema (`ddl_outbox(...)[1:]`, Alembic sem `CREATE SCHEMA`); `httpx.Timeout` é por fase, então o timeout total usa `asyncio.wait_for`; `test_fluxo.py` exige parar o `explant-climate-worker` real, que disputa a fila `climate.commands`.
- Testes do climate usam `TESTE_PG_CLIMATE_DSN`, `TESTE_PG_PROJECTOR_DSN` e `TESTE_AMQP_URL` (entram no README na 3.2).
- 3.1: o lado da Lambda roda no container do climate-worker importando `proj-lambda/lambda_function.py` por volume somente leitura (`LAMBDA_DIR`), com stubs de `requests`, `pandas` e `aquacrop`; prova parse e expressão da ET0, não o pandas real. A imagem `:teste` copia `tests/` no build: teste novo exige `--build` ou volume.
- 3.1: a fórmula usa a radiação de superfície onde Hargreaves usa a extraterrestre (já em `kb-nasa-power`); o teste fixa a equivalência com a Lambda, não a correção da fórmula.
