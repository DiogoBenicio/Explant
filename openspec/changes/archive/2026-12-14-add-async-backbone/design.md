# Design

## Context

Ver proposal.md — Why. Hoje o repositório tem a Lambda (`proj-lambda/`), o front estático (`explant-web/`) e nenhum container. Restrições: sem nuvem por enquanto (tudo local em Docker), Python como linguagem dos serviços, nomes `explant-<nome>-<tipo>`. Decisões de iniciativa já tomadas: saga orquestrada, SSE, CQRS, outbox e inbox, gateway em FastAPI e nginx na borda (`openspec/roadmap.md`). Este design define o que **todas** as changes seguintes reutilizam: layout, topologia, envelope, catálogo de mensagens, bancos e compose.

## Goals / Non-Goals

**Goals:**
- Base reutilizável: uma biblioteca compartilhada que nenhum serviço reimplementa.
- Compose completo desde já, para que cada change seguinte só tire o seu serviço do profile `pendente`.
- Testes P0 da mensageria (perda e duplicação) automatizados.

**Non-Goals:**
- Alta disponibilidade do broker e dos bancos (um nó de cada, local).
- Observabilidade além de logs JSON e da saúde (métricas e tracing ficam para depois).

## Decisions

### D1. Layout e build
```
docker-compose.yml          .env.example   .env (git-ignored)
services/
  explant-shared/           pacote Python explant_shared (envelope, contratos, outbox, inbox, broker, logs)
  explant-gateway-api/      FastAPI
  explant-projector-worker/
  explant-weather-worker/   (change 2)
  explant-climate-worker/   (change 5)
  explant-simulation-worker/(change 6)
  explant-proxy-nginx/      nginx.conf
  explant-database/         init SQL (schemas e papéis)
explant-web/                front atual, servido pelo nginx
```
O contexto de build de todas as imagens é a raiz do repositório. Assim cada `Dockerfile` copia `services/explant-shared` e, na change 6, `proj-lambda/regions.json` (fonte única do catálogo de regiões). Alternativa descartada: publicar `explant-shared` como pacote. Seria mais isolado, mas exige registro e versionamento antes de existir um segundo consumidor externo.

### D2. Stack
Python 3.12; FastAPI + uvicorn no gateway; **FastStream (RabbitMQ)** para publicar e consumir, porque é declarativo, usa pydantic e gera a documentação AsyncAPI dos contratos; SQLAlchemy 2 assíncrono + asyncpg; Alembic com uma trilha de migração por dono de schema; structlog para logs JSON; pytest + pytest-asyncio.
Alternativas descartadas:
- Celery: modela tarefas, não eventos, e acopla quem pede ao backend de resultado.
- aio-pika puro: mais código de infraestrutura para manter.
- Kafka: pesado demais para rodar local, e não precisamos de replay de log.

### D3. Topologia do RabbitMQ
| Exchange | Tipo | Uso |
|---|---|---|
| `explant.commands` | direct | comandos; uma fila por serviço destino, consumidores competem |
| `explant.events` | topic | eventos; uma fila por assinante, ligada por padrão (`weather.#`, `simulation.*`) |
| `explant.retry` | direct | filas `<fila>.retry.5s`, `.30s` e `.5m` com TTL que devolvem a mensagem à fila de origem |
| `explant.dlx` | direct | fila morta `<fila>.dlq` por fila de origem |

Imagem fixa `rabbitmq:4.1-management-alpine`. Filas *quorum* e duráveis com `x-delivery-limit` explícito; publisher confirms; `prefetch` 10. Os atrasos de retentativa vêm de `MENSAGERIA_RETRY_ATRASOS` (padrão `5s,30s,5m`, curtos nos testes); o reenvio publica na `explant.retry` com confirmação e só então confirma a original. Nome de fila: `<serviço>.<assunto>` (ex.: `projector.events`, `simulation.commands`). A retentativa conta as passagens pelo cabeçalho `x-explant-tentativa`.

### D4. Envelope e catálogo de mensagens (v1)
O envelope está na spec `messaging-backbone`. O catálogo é **código** em `explant_shared.contratos`, com um modelo pydantic de payload por `type`, e é a fonte única para todas as changes:

| type | Natureza | Produtor | Consumidores | Change |
|---|---|---|---|---|
| `pipeline.ping` | evento | gateway | projector | 1 |
| `weather.station.discovered` | evento | weather | projector | 2 |
| `weather.observation.collected` | evento (lote ≤ 500) | weather | projector | 2 |
| `weather.source.health` | evento | weather | projector | 2 |
| `climate.series.build` | comando | simulation | climate | 5 |
| `climate.series.ready` / `climate.series.failed` | evento | climate | simulation | 5 |
| `simulation.run` | comando | gateway | simulation | 6 |
| `simulation.status_changed` / `simulation.completed` / `simulation.failed` | evento | simulation | projector, gateway | 6 |

Uma mudança incompatível de payload cria `version` 2; o consumidor aceita as duas versões durante a transição.

### D5. Outbox e relay
Cada serviço que publica tem a tabela `<schema>.outbox (id, envelope jsonb, exchange, routing_key, criado_em, enviado_em, tentativas)`. O relay roda dentro do próprio serviço: lê pendentes em ordem de `id` (`FOR UPDATE SKIP LOCKED`), publica com confirmação e marca `enviado_em`. É acordado por `LISTEN/NOTIFY` e faz varredura de segurança a cada 1 s. A ordem entre mensagens não é garantida para consumidores com várias réplicas, por isso todo consumidor tolera mensagem fora de ordem (upsert e comparação de `occurred_at`).

### D6. Inbox
Tabela `<schema>.inbox (message_id, consumidor, type, processado_em)` com PK `(message_id, consumidor)`, em que `consumidor` é o nome da fila: dois consumidores do mesmo serviço que assinam o mesmo evento aplicam o efeito cada um. O efeito e o `INSERT` na inbox vão na mesma transação; um conflito de chave significa duplicata, e a mensagem é confirmada sem efeito. Registros com mais de 7 dias são apagados por um job diário, que também apaga a outbox já enviada com mais de 7 dias.

### D7. Bancos: um schema e um papel por serviço
`explant-weather-db` é uma instância própria do weather, como pedido. No `explant-database`, cada serviço tem schema e papel próprios, criados por um init em `.sh` (o `.sql` não lê variáveis) a partir das senhas do `.env`, que só roda com volume vazio. `ALTER DEFAULT PRIVILEGES FOR ROLE explant_projector IN SCHEMA leitura GRANT SELECT ON TABLES TO explant_gateway, explant_climate` garante a leitura das tabelas criadas depois:

| Papel | Escreve | Lê |
|---|---|---|
| `explant_gateway` | `gateway` (outbox) | `leitura` |
| `explant_projector` | `leitura`, `projector` (inbox) | — |
| `explant_climate` | `climate` (outbox, inbox, cache) | `leitura` |
| `explant_simulation` | `simulacao` (saga, outbox, inbox) | — |

Trade-off: são menos containers que um banco por serviço, e o isolamento é garantido por permissão. Mover um serviço para uma instância própria depois muda só a DSN dele. Alternativa descartada: um Postgres por serviço agora, que dá 4 containers a mais sem ganho real enquanto tudo roda numa máquina.

### D8. Compose
Os 9 containers ficam declarados. Na subida padrão, a partir desta change: `explant-proxy-nginx`, `explant-gateway-api`, `explant-mensageria-broker`, `explant-database` e `explant-projector-worker`. No profile `pendente`: `explant-weather-worker`, `explant-weather-db`, `explant-climate-worker` e `explant-simulation-worker`.
- **Healthchecks:** `pg_isready`, `rabbitmq-diagnostics ping`, HTTP `/api/health` e, nos workers, um arquivo de heartbeat.
- **Dependências:** `depends_on: condition: service_healthy`; `restart: unless-stopped`; sem `healthcheck.start_interval` (exige Docker Engine 25; o host tem 24).
- **Build:** contexto na raiz com `.dockerignore` excluindo `.env`, `.env.*`, `.git`, `doc/` e `**/__pycache__`; os pendentes têm Dockerfile placeholder até sua change.
- **Variáveis:** senhas como `${VAR:?defina VAR no .env}`; DSNs montadas no compose a partir das partes do `.env`.

| Porta | Publicação |
|---|---|
| `EXPLANT_HTTP_PORT` (8080) | todas as interfaces |
| `EXPLANT_DB_PORT`, `WEATHER_DB_PORT`, `RABBITMQ_MANAGEMENT_PORT` | `127.0.0.1` |

Volumes nomeados para os dois bancos e para o broker.

### D9. nginx
- `location /` serve `explant-web/`, montado somente leitura.
- `location /api/` faz `proxy_pass` ao gateway com `limit_req` (zona por IP, `EXPLANT_RATE_LIMIT_POR_MIN`, rajada 20, `limit_req_status 429`; é a única mitigação de abuso do `POST /api/health/pipeline`, que é público e sem autenticação; atrás do userland-proxy do Docker todos os clientes podem compartilhar um IP e o mesmo balde, aceitável em ambiente local); `resolver 127.0.0.11` com variável no `proxy_pass`, para o nginx subir com o gateway fora.
- `location ~ ^/api/.+/events$` usa `proxy_buffering off`, `proxy_http_version 1.1`, `Connection ''` e `proxy_read_timeout 15m` e repete o `limit_req` (a regex tem precedência sobre `/api/`). O eco de teste `GET /api/teste/eco/events` casa com ela.
- `error_page 400 413 414 429 502 503 504` devolve JSON para erros da própria borda; sem `proxy_intercept_errors`, para não trocar o corpo dos 503/504 do gateway.
- Os valores vêm de template (`envsubst` da imagem oficial).

### D10. Testes
- **Unitários** por serviço com pytest.
- **Integração** marcada `@pytest.mark.integracao`, rodando contra o compose de pé (broker e bancos reais).
- Framework iniciado nesta change: `pyproject.toml` (`asyncio_mode=auto`, marcador `integracao`), stage `teste` nos Dockerfiles; tudo roda em container Python 3.12 (o host tem 3.10). Os testes do `explant-shared` rodam na imagem de um serviço.
- Comando documentado no README: `docker compose run --rm <serviço> pytest`.
- Indisponibilidade sem socket do Docker em container: a parada do broker é orquestrada no host por `services/scripts/teste-resiliencia.sh` (`docker compose stop/start` em volta do pytest); a falha de banco de um consumidor é simulada por SQL (`ALTER ROLE ... NOLOGIN` + `pg_terminate_backend` por 10 s). Alternativas descartadas: container de teste com o socket do Docker (poder de root) e Toxiproxy (dependência a mais).

### D11. Sistema de agentes
- O agente `backend` passa a cobrir `services/`, além de `proj-lambda/`.
- Novas kb: `kb-messaging` (topologia, envelope, catálogo, outbox e inbox, armadilhas) e `kb-services` (layout, compose, `.env`, como rodar e testar).
- No mapa do CLAUDE.md (capability sem crase, como o script exige). Até a tarefa 4.3, os pacotes usam `kb-architecture`, `kb-security` e `kb-testing`, e as `kb-*` novas são criadas (4.2) antes de entrar no mapa (4.3):

| Capability | kb |
|---|---|
| local-orchestration | `kb-services`, `kb-security` |
| messaging-backbone | `kb-messaging` |
| read-projection | `kb-messaging`, `kb-services` |
| api-gateway | `kb-services`, `kb-security` |

## Risks / Trade-offs

- [Outbox com relay embutido para quando o serviço para] → a mensagem fica pendente e sai quando o serviço volta; não se perde.
- [Ordem de eventos não garantida] → upsert e comparação de `occurred_at` em todo consumidor (D5).
- [Schemas no mesmo Postgres criam acoplamento operacional (backup, versão)] → isolamento por papel; migração para instância própria muda só a DSN.
- [FastStream é menos difundido que aio-pika] → fica encapsulado em `explant_shared.broker`; trocar afeta um módulo só.
- [Segredos no `.env` local] → arquivo com permissão 600, fora do git, e `.env.example` sem valores.
- [Contexto de build na raiz expõe o `.env`] → `.dockerignore` (D8).

**Plano de testes por risco (lente bmad-tea-test-design):**
- **P0** — integração:
  - broker parado 30 s sem perda;
  - mensagem duplicada sem efeito duplo;
  - mensagem malformada vai para a fila morta;
  - 3 falhas levam à fila morta sem bloquear a fila.
- **P1** — integração:
  - saúde com dependência fora;
  - `/api/health/pipeline` com o projector parado;
  - papel do gateway sem escrita em `leitura`.
- **P2** — manual:
  - limite da borda;
  - SSE sem buffer, com o eco `GET /api/teste/eco/events` registrado só com `EXPLANT_TESTE_SSE=true` (padrão falso).

## Migration Plan

Aditivo: nada existente muda. Subir com `docker compose up -d`. Rollback com `docker compose down -v` (remove volumes) e reverter o commit.
