---
name: kb-services
description: Layout de services/, docker compose, .env, bancos e papéis, como rodar e testar os serviços assíncronos e armadilhas. Carregue em tarefa em services/ ou compose.
---

# Serviços e compose

Fontes: `docker-compose.yml`, `.env.example`, `README.md` (seções "Serviços assíncronos", "Testes"), `services/`, `design.md` (D1, D7–D10)

## Layout
- `services/explant-{shared,gateway-api,projector-worker,proxy-nginx,database}` com código; `explant-weather-worker`, `explant-climate-worker` e `explant-simulation-worker` (código, alembic próprio, pacote `explant_simulation`). `services/scripts/teste-resiliencia.sh`.
- Build com contexto na raiz; `.dockerignore` exclui `.env*`, `.git`, `doc/`. Cada Dockerfile copia `services/explant-shared`; stages `runtime` e `teste` (pytest).
- nginx: `services/explant-proxy-nginx/templates/default.conf.template` (envsubst) serve `explant-web/` em `/` e proxia `/api/`.

## Compose e .env
- Subida padrão: 9 containers (nginx, gateway, broker, database, projector, weather-worker, weather-db, climate-worker, simulation-worker). Profile `pendente` só para fontes pendentes.
- `SIMULATION_*`: `SAGA_TIMEOUT_S` 180 (worker e gateway), `CONCORRENCIA` 2 (worker), `MAX_EM_ANDAMENTO_POR_IP` 3 e `SSE_MAX_CONEXOES` 200 (gateway).
- `.env` (git-ignored) vem de `.env.example`; senhas obrigatórias `${VAR:?...}`. Portas de banco e painel do broker só em `127.0.0.1`; HTTP em `EXPLANT_HTTP_PORT` (8080).
- `EXPLANT_BUILD_TARGET` (`runtime` padrão, `teste`) define target e tag da imagem (`:runtime`/`:teste`); sem a tag, a imagem de teste sobrescrevia a de execução e `up -d` subia o pytest.
- `EXPLANT_TESTE_SSE=true` habilita o eco `GET /api/teste/eco/events`; credenciais de fontes só entram com a change da fonte.

## Banco
- Init `services/explant-database/init/01-papeis-e-schemas.sh`, só com volume vazio. Papéis: `explant_gateway` (schema `gateway`), `explant_projector` (`leitura`, `projector`), `explant_climate`, `explant_simulation`; leitura em `leitura` por default privileges.
- Alembic por serviço, aplicado na subida: weather-worker: `alembic/` (0001 schema `clima`, 0002 brutas); projector em `app/migracao.py` (`alembic upgrade head` em `main.py`).

## Rodar e testar
- Unitário/integração em container (`docker compose run --rm --build --no-deps --user $(id -u):$(id -g) <serviço> pytest -p no:cacheprovider ...`); comandos completos no README.
- Weather: `TESTE_WEATHER_PG_DSN`; testes sobre a imagem `:teste` com `-v` em /app e /srv/explant-shared. Worker: `pytest -p no:cacheprovider` (`test_unidade`, `test_saga_integracao` com broker real; equivalência com `LAMBDA_DIR`, `kb-aquacrop`).
- Integração lê `TESTE_AMQP_URL`, `TESTE_PG_DSN` (admin), `TESTE_PG_GATEWAY_DSN`, `TESTE_PG_PROJECTOR_DSN`, `TESTE_PG_CLIMATE_DSN`.
- Pare `explant-climate-worker` antes do `test_fluxo.py` (disputa `climate.commands`); religue com `up -d --build --no-deps`.
- Pare `explant-projector-worker` antes da integração (ele disputa `projector.events` e a suíte recria `leitura.pings`); religue com `up -d --build`.
- Prefixo `teste.`; exporte `EXPLANT_BUILD_TARGET=teste` após carregar o `.env`. Resiliência: `services/scripts/teste-resiliencia.sh 30`; geral: `kb-testing`.

## Armadilhas
- Rotas de clima (`gateway-api/app/clima.py`): `_executar` = transação `READ ONLY` + `statement_timeout` 2 s (estouro → 503); limites: raio ≤ 200, `latest` corta 500 estações, offset ≤ 10.000.000, série ≤ 31 dias. `explant-shared/geo.py` (distância); índices em `leitura.estacao`: migração projector `0004`.
- Simulação: worker em `python:3.11-slim` (numpy 1.23.5 sem wheel no 3.12), `pip install --only-binary=:all:` e shared com `--ignore-requires-python` (shared pede >=3.12). Gateway copia `regions.json`, tem `gateway.simulacao_pedido` (migrações 0002/0003) e `app/sse.py`: assinante próprio, fila exclusiva `gateway.sse.<uuid>` fora de `declarar_topologia`, `broker.start()` em `_conectar_broker`. Hipótese: `ACK_FIRST` + exclusiva após reconexão do broker não foi validado com broker real.
- Papel do serviço não cria schema: `ddl_outbox(...)[1:]` e Alembic sem `CREATE SCHEMA` (init do banco cria). `httpx.Timeout` é por fase: timeout total com `asyncio.wait_for`.
- Heartbeat do projector: `SELECT 1` + `broker.ping`, limite 30 s. Gateway limpa a própria outbox (`inbox=False`); projector retém 7 dias em `leitura.pings`. Tabela lida por outro serviço (`leitura.pings`) deve constar no design.
- weather-worker sem `env_file` (lista explícita). Projector fora: relay do weather loga `relay_sem_rota`; `projector.events` ligada a `weather.#`.
- nginx repassa `X-Correlation-Id` (ou `$request_id`); erros da requisição usam URI interna `/_erro/*` (named location dá 500; 494 = cabeçalho grande).
- nginx: `resolver 127.0.0.11` + variável no `proxy_pass` (sobe sem o gateway); `limit_req` devolve 429 JSON (rajada 20), e o SSE casa a regex `^/api/.+/events$` antes de `/api/`.
- Caches root: use `--user` e `-p no:cacheprovider`. Docker 24: sem `healthcheck.start_interval`.
- A integração da biblioteca cria/apaga schemas `teste*` e `t_consumidor*` com o papel admin.
