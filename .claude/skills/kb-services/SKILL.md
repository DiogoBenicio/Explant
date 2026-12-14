---
name: kb-services
description: Layout de services/, docker compose, .env, bancos e papéis, como rodar e testar os serviços assíncronos e armadilhas. Carregue em tarefa em services/ ou compose.
---

# Serviços e compose

Fontes: `docker-compose.yml`, `.env.example`, `README.md` (seções "Serviços assíncronos", "Testes"), `services/`, `design.md` (D1, D7–D10)

## Layout
- `services/explant-{shared,gateway-api,projector-worker,proxy-nginx,database}` com código; `explant-{weather,climate,simulation}-worker` só com Dockerfile placeholder. `services/scripts/teste-resiliencia.sh`.
- Build com contexto na raiz; `.dockerignore` exclui `.env*`, `.git`, `doc/`. Cada Dockerfile copia `services/explant-shared`; stages `runtime` e `teste` (pytest).
- nginx: `services/explant-proxy-nginx/templates/default.conf.template` (envsubst) serve `explant-web/` em `/` e proxia `/api/`.

## Compose e .env
- Subida padrão: 5 containers (nginx, gateway, broker, database, projector). Profile `pendente`: weather-worker, weather-db, climate-worker, simulation-worker (`docker compose --profile pendente config --services`).
- `.env` (git-ignored) vem de `.env.example`; senhas obrigatórias `${VAR:?...}`. Portas de banco e painel do broker só em `127.0.0.1`; HTTP em `EXPLANT_HTTP_PORT` (8080).
- `EXPLANT_BUILD_TARGET` (`runtime` padrão, `teste`) define target e tag da imagem (`:runtime`/`:teste`); sem a tag, a imagem de teste sobrescrevia a de execução e `up -d` subia o pytest.
- `EXPLANT_TESTE_SSE=true` habilita o eco `GET /api/teste/eco/events`.

## Banco
- Init `services/explant-database/init/01-papeis-e-schemas.sh`, só com volume vazio. Papéis: `explant_gateway` (schema `gateway`), `explant_projector` (`leitura`, `projector`), `explant_climate`, `explant_simulation`; leitura em `leitura` por default privileges.
- Alembic por serviço, aplicado na subida: projector em `app/migracao.py` (`alembic upgrade head` em `main.py`).

## Rodar e testar
- Unitário/integração em container (`docker compose run --rm --build --no-deps --user $(id -u):$(id -g) <serviço> pytest -p no:cacheprovider ...`); comandos completos no README.
- Integração lê `TESTE_AMQP_URL`, `TESTE_PG_DSN` (admin), `TESTE_PG_GATEWAY_DSN`, `TESTE_PG_PROJECTOR_DSN`.
- Pare `explant-projector-worker` antes da integração (ele disputa `projector.events` e a suíte recria `leitura.pings`); religue com `up -d --build`.
- Prefixo `teste.` nas chaves de roteamento; exporte `EXPLANT_BUILD_TARGET=teste` depois de carregar o `.env`.
- Marcador `integracao`; resiliência: `services/scripts/teste-resiliencia.sh 30`. Geral de testes: `kb-testing`.

## Armadilhas
- Gateway limpa a própria outbox (`inbox=False`); projector retém 7 dias em `leitura.pings`. Tabela lida por outro serviço (`leitura.pings`) deve constar no design.
- Heartbeat do projector depende de `SELECT 1` + `broker.ping`; limite 30 s.
- weather-worker sem `env_file`: lista explícita de variáveis.
- nginx repassa `X-Correlation-Id` (ou `$request_id`); erros da requisição usam URI interna `/_erro/*` (named location dá 500; 494 = cabeçalho grande).
- Docker 24 do host: sem `healthcheck.start_interval`.
- nginx: `resolver 127.0.0.11` + variável no `proxy_pass` (sobe sem o gateway); `limit_req` devolve 429 JSON (rajada 20), e o SSE casa a regex `^/api/.+/events$` antes de `/api/`.
- Caches root: containers rodam como root e sujam o host; use `--user` e `-p no:cacheprovider`.
- A integração da biblioteca cria/apaga schemas `teste*` e `t_consumidor*` com o papel admin.
- Mensageria: `kb-messaging`.
