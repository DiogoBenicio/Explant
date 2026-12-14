# Proposal

## Why

O Explant vai virar um conjunto de microserviços Python que conversam só por mensageria (ver `openspec/roadmap.md`). A maior incerteza é a própria base: entregar mensagens entre serviços sem perder nem duplicar efeito. Validar isso primeiro, com um evento de teste ponta a ponta e antes de qualquer fonte real, reduz o risco de todas as changes seguintes.

## What Changes

**Must**
- Um único `docker-compose.yml` na raiz com **todos** os containers da iniciativa, nomeados `explant-<nome>-<tipo>`. Os que ainda não têm código ficam no profile `pendente` e saem dele na change que os implementa.
- `.env.example` versionado com todas as variáveis da iniciativa; `.env` local fora do git (já criado com senhas internas geradas e chaves das fontes vazias).
- `explant-proxy-nginx`: borda HTTP única. Serve `explant-web/` em `/` e encaminha `/api/` ao gateway na mesma origem, com SSE sem buffer e limite de requisições.
- `explant-mensageria-broker` (RabbitMQ) com a topologia da iniciativa: exchange de comandos, exchange de eventos, retentativa com atraso e fila morta.
- `explant-database` (Postgres principal) com um schema e um papel por serviço.
- Biblioteca compartilhada `services/explant-shared`: envelope versionado, catálogo de tipos de mensagem, outbox com relay, inbox idempotente, logs estruturados.
- `explant-gateway-api` (FastAPI) com `/api/health` e `/api/health/pipeline`, que verifica o caminho ponta a ponta.
- `explant-projector-worker`: escreve a projeção de leitura (CQRS) a partir de eventos, começando pelo evento de teste.
- Painel do RabbitMQ e portas dos bancos só em `127.0.0.1`.
- Testes com pytest nos serviços Python.
- O sistema de agentes passa a cobrir `services/`: novas `kb-*`, mapa do CLAUDE.md e `config.yaml`.

**Should**

**Could**
- Nada.

Não altera o contrato público da API (simulation-api); a Lambda e o `explant-web/` continuam como estão.

## Capabilities

### New Capabilities
- `local-orchestration`: compose único, configuração por ambiente, portas expostas e borda HTTP (nginx).
- `messaging-backbone`: envelope, comandos e eventos, outbox, inbox, retentativa e fila morta.
- `read-projection`: banco principal como modelo de leitura alimentado só por eventos.
- `api-gateway`: único serviço HTTP de negócio; saúde, verificação ponta a ponta e formato de erro.

### Modified Capabilities

Nenhuma.

## Impact

- Novo: `docker-compose.yml`, `.env.example`, `.gitignore`, `services/` (`explant-shared`, `explant-gateway-api`, `explant-projector-worker`, `explant-proxy-nginx`, `explant-database`).
- Docs e agentes: README, `openspec/config.yaml`, CLAUDE.md (mapa), agente `backend` passa a cobrir `services/`, novas `kb-messaging` e `kb-services`.
- Dependências novas (só nos serviços): FastAPI, FastStream (RabbitMQ), SQLAlchemy 2 + asyncpg, Alembic, pydantic 2, structlog, pytest.
- Requer Docker com Compose v2 na máquina de desenvolvimento.

## Fora de escopo

- Fontes de clima, série climática e simulação (changes 2 a 6 do roadmap).
- Qualquer mudança em `proj-lambda/`, `explant-web/` e no proxy CORS atual.
- Autenticação de usuários e implantação em nuvem.

## Métrica de sucesso

`docker compose up -d` deixa todos os containers fora do profile `pendente` saudáveis em até 120 s. `POST /api/health/pipeline` responde `ok` com atraso ponta a ponta abaixo de 5 s. Com o broker parado por 30 s, nenhum evento de teste se perde.
