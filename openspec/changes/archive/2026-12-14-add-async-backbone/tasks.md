# Tasks

## 1. Orquestração, configuração e bancos

- [x] 1.1 [backend] Criar `docker-compose.yml` na raiz com os 9 containers do D8 (pendentes no profile `pendente`), healthchecks, `depends_on` saudável, volumes nomeados e portas do D8; `.dockerignore` na raiz excluindo `.env`, `.env.*`, `.git`, `doc/` e `**/__pycache__`; Dockerfiles de gateway e projector (Python 3.12, `COPY services/explant-shared`) e Dockerfile placeholder nos pendentes; sem `healthcheck.start_interval` (Docker 24); verificar com `docker compose config --services` (9 serviços) e `docker compose --profile pendente config` sem erro
- [x] 1.2 [backend] Conferir `.env.example` contra todas as variáveis usadas no compose e manter `.env` fora do git; verificar o cenário "Variável obrigatória ausente" (subida sem `EXPLANT_DB_ADMIN_PASSWORD` falha nomeando a variável) e o cenário "Segredo fora do git" (`git check-ignore .env`)
- [x] 1.3 [backend] Escrever o init SQL de `services/explant-database/` como script `.sh` (lê as senhas do ambiente; roda só com volume vazio) com os schemas e papéis do D7 e os privilégios padrão de `leitura`; verificar o cenário "Escrita indevida" (papel `explant_gateway` recebe permissão negada ao inserir em `leitura`)
- [x] 1.4 [backend] Escrever `services/explant-proxy-nginx/` (static, `/api/`, SSE, `limit_req` com status 429 também na location SSE, 429/502/503/504 da borda em JSON sem `proxy_intercept_errors`, `resolver 127.0.0.11` com variável no `proxy_pass`); verificar com curl os cenários "Página e API na mesma origem", "Gateway fora" e "Rajada acima do limite"

## 2. Biblioteca compartilhada (services/explant-shared)

- [x] 2.0 [testes] Iniciar o framework pytest dos serviços (D10): `pyproject.toml` com o marcador `integracao` e `asyncio_mode=auto`, stage `teste` nos Dockerfiles com as dependências de teste, testes do `explant-shared` rodando na imagem de um serviço e script no host `services/scripts/teste-resiliencia.sh`; verificar rodando a suíte vazia em container Python 3.12

- [x] 2.1 [backend] Envelope pydantic, catálogo com `pipeline.ping` implementado (os demais tipos do D4 entram na change que os produz) e validação; verificar com testes unitários de mensagem válida e malformada passando
- [x] 2.2 [backend] Outbox e relay com publisher confirms e `LISTEN/NOTIFY` (D5); verificar com o teste de integração "Broker fora" (30 s parado, zero perda) e "Falha antes do commit"
- [x] 2.3 [backend] Consumidor base com inbox (D6), declaração da topologia (D3), retentativa 5 s/30 s/5 min e fila morta; verificar com os testes de integração "Mensagem entregue duas vezes", "Falha transitória", "Falha permanente", "Mensagem malformada", "Evento com dois assinantes" (duas filas de teste ligadas a `explant.events` recebem uma cópia cada) e "Comando com réplicas" (dois consumidores na mesma fila de comandos; só um recebe); reenvio publica na `explant.retry` com confirmação antes do ack da original; atrasos em `MENSAGERIA_RETRY_ATRASOS`; job diário apaga inbox e outbox enviada com mais de 7 dias
- [x] 2.4 [backend] Logs JSON com `message_id`, `type` e `correlation_id` (structlog); verificar o cenário "Seguir um pedido" filtrando os logs de um ping

## 3. Serviços

- [x] 3.1 [backend] `explant-projector-worker`: consome `pipeline.ping` e grava em `leitura` com o atraso; a migração Alembic do schema roda na subida, antes de consumir; verificar com os testes dos cenários "Ping projetado" e "Operação normal" (100 pings, atraso ≤ 5 s)
- [x] 3.2 [backend] `explant-gateway-api`: `/api/health`, `POST /api/health/pipeline`, formato de erro, eco SSE `GET /api/teste/eco/events` registrado só com `EXPLANT_TESTE_SSE=true` e migração Alembic na subida; verificar com os testes dos cenários "Tudo saudável", "Broker fora", "Caminho íntegro", "Projeção parada", "Rota inexistente" e "Falha inesperada"
- [x] 3.3 [testes] Verificação integrada com `docker compose up -d`: cenários "Subida padrão" (saudáveis em ≤ 120 s), "Container pendente", "Banco fora da rede externa" e "Evento sem atraso" (com `EXPLANT_TESTE_SSE=true`); "Banco fora da rede externa" verificado por `docker compose port` e `ss -ltn` mostrando `127.0.0.1`; registrar o resultado no fim deste arquivo

## 4. Documentação e sistema de agentes

- [x] 4.1 [docs] README: seção "Serviços assíncronos (docker compose)" com pré-requisitos, `.env`, subida, portas, saúde e testes; verificar executando os comandos como documentados
- [x] 4.2 [docs] knowledge-curator no modo bootstrap cria `kb-messaging` e `kb-services` (≤ 40 linhas cada) a partir do código desta change; verificar com o script de verificação com código 0
- [x] 4.3 [docs] `openspec/config.yaml` (componentes `services/`, as 4 capabilities e a convenção de testes, que deixa de dizer que não há suíte), CLAUDE.md (linhas do mapa do D11 sem crase na coluna Capability; agente `backend` cobrindo `services/`), `.claude/agents/backend.md` e o check 4 de `.claude/scripts/check-agent-system.sh` aceitando capabilities de `openspec/changes/*/specs/`; verificar com `.claude/scripts/check-agent-system.sh` com código 0

## 5. Atualizar micro skills

- [x] 5.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Resultado da verificação integrada (3.3)

Data: 2026-12-14. Stack: `EXPLANT_TESTE_SSE=true docker compose up -d --build`, volumes novos; Docker Compose v2.21. Nada foi marcado no `tasks.md` por este agente.

| Cenário | Comando / método | Resultado |
|---|---|---|
| Subida padrão | `docker compose up -d --build` com volumes vazios; espera até os 5 containers ficarem `healthy` | passou: 49 s (limite 120 s); 5 containers (nginx, gateway, broker, database, projector) |
| Container pendente | `docker compose config --services` (5 serviços, os 4 pendentes fora) e `--profile pendente config --services` (9); `docker compose ps -a` lista só 5 | passou |
| Página e API na mesma origem | `GET /` devolve o explant-web (título "Explant - Fazendinha"); `GET /api/health` 200 `{"status":"ok","dependencias":{"broker":"ok","database":"ok"}}`; `GET /api/nada` 404 | passou |
| Pipeline | `POST /api/health/pipeline` 200 `{"status":"ok","atraso_ms":...}` (25 a 444 ms, o primeiro após a subida é o mais lento) | passou |
| Evento sem atraso | `curl -N /api/teste/eco/events` via nginx; evento a evento com `date` | passou: um evento por segundo, atraso entre emissão e recebimento de 2 a 4 ms |
| Banco fora da rede externa | `docker compose port explant-database 5432` = `127.0.0.1:5432`; `explant-mensageria-broker 15672` = `127.0.0.1:15672`; `ss -ltn` mostra `127.0.0.1:5432` e `127.0.0.1:15672` e `0.0.0.0:8080`; conexão ao IP externo da máquina (`172.25.157.166`) nas portas 5432 e 15672: recusada; 8080: aberta | passou |
| Biblioteca (unitário) | `pytest /srv/explant-shared/tests -m "not integracao"` | 40 passed |
| Biblioteca (integração) | idem `-m integracao` com `TESTE_PG_DSN` e `TESTE_AMQP_URL` | 11 passed, 1 skipped (o `broker_fora_30s`, que exige `SINAL_DIR`) |
| Gateway | unitário `-m "not integracao"` / integração `-m integracao` | 7 passed / 7 passed |
| Projector | integração `-m integracao` (não há unitários) | 3 passed ("Ping projetado", "Operação normal" com 100 pings e atraso ≤ 5 s, duplicata) |
| Broker fora | `services/scripts/teste-resiliencia.sh 30` (broker parado 30 s, 20 mensagens na outbox) | passou: 1 passed, zero perda; o gateway fica `unhealthy` durante a janela e volta sozinho |
| Seguir um pedido | `POST /api/health/pipeline`, depois `docker compose logs explant-gateway-api explant-projector-worker \| grep <X-Correlation-ID>` | passou após correção: `publicada` e `requisicao` (gateway) e `processada` (projector) com o mesmo `correlation_id` |

Os comandos de teste foram executados como documentados no README (seção "Testes"), extraídos do próprio arquivo.

### Correções feitas durante a integração

- `services/explant-projector-worker/tests/test_projecao.py`: variáveis unificadas em `TESTE_PG_PROJECTOR_DSN` e `TESTE_AMQP_URL` (eram `TESTE_DSN` e `TESTE_AMQP`); o fixture descarta a fila real `projector.events` antes de começar (outras suítes deixavam pings nela, o que dava `MultipleResultsFound`).
- `services/explant-gateway-api/tests/test_gateway_integracao.py`: a projeção simulada e o DDL de `leitura.pings` seguem a tabela real da migração (`sequencia integer NOT NULL`, `atraso` gerado); antes o insert falhava com "cannot insert a non-DEFAULT value into column atraso".
- `services/explant-shared/tests/integracao/`: as chaves de roteamento de teste passaram de `pipeline.*` para `teste.*`, porque os testes publicavam na `explant.events` real e o projector do compose consumia os pings de teste (payload sem `sequencia`), enchendo `projector.events.dlq` (128 mensagens).
- `services/scripts/teste-resiliencia.sh`: o `-k broker_fora` selecionava o teste do gateway; agora roda `pytest /srv/explant-shared/tests -m integracao -k broker_fora_30s`.
- `services/explant-shared/explant_shared/relay.py`: log `publicada` (com `message_id`, `type`, `correlation_id`) após a confirmação do broker; sem ele "Seguir um pedido" não mostrava a publicação.
- `docker-compose.yml`: a tag da imagem do gateway e do projector passou a `:${EXPLANT_BUILD_TARGET:-local}` (`:runtime` com o `.env` padrão e `:teste`); antes a imagem de teste sobrescrevia a de execução e um `up -d` seguinte subia o pytest no lugar do serviço.
- `services/explant-gateway-api/pytest.ini` e `services/explant-projector-worker/pytest.ini`: `asyncio_default_fixture_loop_scope = function` (silencia o aviso do pytest-asyncio).
- `README.md`: seção "Testes" reescrita com os comandos reais (unitário e integração por suíte, tabela das variáveis `TESTE_*`, projector real parado durante a integração, resiliência) e nova seção "Seguir um pedido".

### Pendências e observações

- A integração do gateway e do projector recria `leitura.pings`/`projector.inbox` e disputa `projector.events` com o projector real: por isso o README manda parar o `explant-projector-worker` antes e religá-lo depois (`up -d --build` ao final).
- A integração da biblioteca cria e apaga schemas `teste*` e `t_consumidor*` no banco do compose com o papel admin (aceitável em ambiente local).
- `down -v` ao final: volumes e containers removidos; as imagens `explant-*:runtime` e `:teste` ficam no cache do Docker.

### Verificação final após a revisão (2026-12-14)

- Compose com volumes novos: 5 saudáveis em 48 s; health 200, pipeline 200 (115 ms), 404 JSON, `X-Correlation-ID` na resposta, eco SSE 1 evento/s.
- "Abuso do ping": 100 POST em rajada → 21 × 200 e 79 × 429; `gateway.outbox` cresceu só pelos 200.
- Suítes: biblioteca 59 unit + 15 integ (1 skip); gateway 7 + 7; projector 3 integ; `teste-resiliencia.sh 30` passou.
- Corrigido nesta rodada: erros da leitura da requisição no nginx (location nomeada dava 500 e o 494 escapava) → URIs internas `/_erro/{400,413,414}`; conferido: URL 9 kB → 414 JSON, cabeçalho 9 kB → 400 JSON, lixo → 400 JSON, corpo 2 MB → 413 JSON, `/_erro/400` externo → 404.
- Heartbeat: limite 60 s → 30 s e `retries` 3 → 2; banco parado → projector `unhealthy` em ~50 s e `healthy` ~30 s após o banco voltar.

## Lacunas de contexto
- (3.3) `EXPLANT_BUILD_TARGET` define a tag da imagem (`:runtime` no `.env`, `:teste` nos testes); sem isso a imagem de teste sobrescrevia a de execução.
- (3.3) As suítes de integração de gateway e projector disputam `projector.events` com o projector real: parar `explant-projector-worker` antes. Chaves de roteamento de teste usam o prefixo `teste.`.
- (3.2) O nome da tabela de projeção (`leitura.pings`) não estava em nenhum artefato; o gateway assumiu outro nome. Contratos de leitura entre serviços precisam estar no design.
- (2.2/2.3) Cada agente escolheu nomes próprios para as variáveis de teste; padrão unificado `TESTE_AMQP_URL`, `TESTE_PG_DSN`, `TESTE_PG_<PAPEL>_DSN`.
- (revisão) `kb-messaging` desatualizada: inbox por `(message_id, consumidor)`, publicação `mandatory` com `MensagemDevolvida` (FastStream 0.7.9 devolve `DeliveredMessage` sem levantar), módulo `explant_shared/comum.py` (`schema_valido`, `motivo_falha`).
- (revisão) Limite conhecido do relay: um lote inteiro (100) de linhas inválidas é relido a cada ciclo e bloqueia as seguintes.
- (revisão) Para `kb-services`: gateway limpa a própria outbox (`inbox=False`); projector tem retenção de 7 dias em `leitura.pings`; heartbeat do projector depende de `SELECT 1` e `broker.ping`; weather-worker sem `env_file` (lista explícita de variáveis); nginx repassa `X-Correlation-Id` ou `$request_id`.
