# Proposal

## Why

Hoje a simulação é uma chamada HTTP bloqueante: Lambda, NASA POWER e AquaCrop numa resposta só, com cadeia de timeouts e novas tentativas no cliente. No modelo assíncrono, o pedido é aceito na hora (`202`), a simulação roda como uma saga orquestrada (clima e depois modelo) e o resultado chega ao navegador por SSE. Assim nenhum serviço espera outro, e as falhas viram estados explicados.

## What Changes

**Must**
- `explant-simulation-worker` sai do profile `pendente`. Roda o mesmo AquaCrop da Lambda (mesmos parâmetros e semântica de `crop`, `agua` e `daily`) e orquestra a saga: `recebida → clima_solicitado → simulando → concluida | falhou`.
- O gateway ganha:
  - `POST /api/simulations` → `202 {id}`, com as mesmas validações e mensagens 400 da simulation-api;
  - `GET /api/simulations/{id}` → estado e resultado a partir da projeção;
  - `GET /api/simulations/{id}/events` → SSE com as mudanças de estado e o resultado.
- Timeout da saga (`SIMULATION_SAGA_TIMEOUT_S`, padrão 180), falhas com motivo, idempotência e limite de simulações simultâneas (`SIMULATION_CONCORRENCIA`, padrão 2).
- Projeção das simulações no `explant-database`.

**Should**
- O resultado de sucesso tem o mesmo corpo da resposta 200 da simulation-api, para o front reaproveitar a exibição sem mudanças.

**Could**
- Nada.

Não altera o contrato público da simulation-api (a Lambda continua igual); cria um contrato novo e paralelo no gateway.

## Capabilities

### New Capabilities
- `simulation-saga`: orquestração assíncrona da simulação (estados, comandos, timeout, falhas, concorrência).

### Modified Capabilities
- `api-gateway`: rotas de pedido, estado e SSE de simulações.
- `read-projection`: projeção do estado e do resultado das simulações.

## Impact

- Novo: `services/explant-simulation-worker/` (código do AquaCrop extraído de `proj-lambda/lambda_function.py` sem alterar a Lambda; catálogo lido de `proj-lambda/regions.json`) e schema `simulacao`. Muda: gateway e projector.
- Depende de `add-async-backbone` e `add-climate-daily-series`.

## Fora de escopo

- Mudanças no front (change 7) e desligar a Lambda.
- Cancelamento de simulação pelo usuário e histórico por usuário (não há autenticação).

## Métrica de sucesso

`POST /api/simulations` responde `202` em menos de 200 ms. Para a região 60 de 2024-10-15 a 2025-03-15, o resultado por SSE tem `prod` com diferença de até 1 % em relação à Lambda, quando o clima vem 100 % da NASA POWER.
