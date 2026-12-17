---
name: kb-architecture
description: Fluxo de uma simulação ponta a ponta, invariantes entre camadas e cadeia de timeouts. Componentes e stack ficam no config.yaml.
---

# Arquitetura (entre camadas)

Fontes: `openspec/config.yaml` (**dono** dos componentes, stack e mapa de capabilities), `README.md` (Architecture), `proj-lambda/lambda_function.py`, `explant-web/app.js`, `explant-web/proxy.py`

## Mapa de pastas
`proj-lambda/` backend (Lambda) · `explant-web/` frontend, minijogo e proxy de dev · `openspec/specs/` e `openspec/changes/` comportamento e mudanças · `doc/` estudos · `.claude/` agentes, skills e script de verificação.

## Fluxo de uma simulação
navegador → `POST /api-proxy` (proxy :8001, só em dev) → Function URL → NASA POWER → AquaCrop (dentro da Lambda) → `{crescimento, solo}` → cliente calcula o score (`kb-scoring`) e calibra o minijogo (`kb-farm-game`).

## Invariantes
- Backend sem estado e sem banco (o cache em DynamoDB é só um TODO).
- O backend devolve métricas físicas; **toda a gamificação fica no cliente**.
- Estado do jogador só no navegador. Não há contas nem servidor de estado.

## Fluxo assíncrono (`services/`)
cliente → nginx → gateway → outbox (mesma transação) → relay → RabbitMQ → projector (inbox idempotente) → `leitura.*` → consulta/SSE. Entrega ao menos uma vez; consumidor idempotente. Detalhes: `kb-messaging`, `kb-services`.

- Simulação: POST → 202 e `simulation.run` → simulation-worker pede a série ao climate-worker → AquaCrop (`modelo.py`, mesmo modelo da Lambda) → `completed`/`failed` → projeção `leitura` → SSE no gateway. Saga limitada por `SIMULATION_SAGA_TIMEOUT_S` (180 s; pedido vencido vira `failed`/`tempo_esgotado`, o gateway fecha após +30 s); cliente espera 200 s.

## Cadeia de timeouts da Lambda (legado, incoerente)
Dentro da Lambda: NASA até 30 s + AquaCrop segundos (limites em `kb-deploy`). Fora: proxy → Lambda **30 s**; cliente 120 s × até 4 tentativas.
- O proxy (30 s) desiste antes da Lambda, que pode passar de 30 s só na NASA. Vira 500, o cliente repete e dispara novas simulações (custo).
- O proxy transforma **todo** erro do upstream em 500, inclusive 400 de validação, e o cliente repete em ≥ 500. Um erro de entrada vira 4 chamadas à Lambda.

## Futuro (fora do código)
Várias fontes climáticas com mensageria: `doc/integracao-fontes-climaticas.md`. Hospedagem do frontend em produção indefinida (Hipótese: arquivos estáticos).
