---
name: kb-testing
description: Estado dos testes do Explant, ferramentas propostas, como verificar manualmente e riscos de domínio que puxam P0. Carregue em tarefa de teste.
---

# Testes

Fontes: `openspec/config.yaml` (convenções), `explant-web/test-api.html`, `proj-lambda/`, `explant-web/`

## Estado atual
- `proj-lambda/`: sem suíte automatizada; `explant-web/` só os testes `node` do fluxo assíncrono; sem CI.
- `services/`: pytest em container (unitário + marcador `integracao`); variáveis `TESTE_AMQP_URL`, `TESTE_PG_DSN`, `TESTE_PG_<PAPEL>_DSN`; chaves com prefixo `teste.`; parar o projector na integração. Detalhes: `kb-services`. Weather: `respx` fixado; ver `kb-weather-sources`.
- Lambda em teste de worker: `LAMBDA_DIR` + volume ro carrega `lambda_function.py` com stubs de `requests`/`pandas`/`aquacrop` (prova parse e ET0, não o pandas real); sem `LAMBDA_DIR` pula. Imagem `:teste` copia `tests/` no build: use `--build` ou volume.
- Simulação: gateway 164, projector 13, worker 24 (inclui "Pico de pedidos" com RabbitMQ real e equivalência com a Lambda), biblioteca 105+16, climate 78; frontend com `node explant-web/tests/*.test.js` (`vm`). Pendente: resiliência orquestrada no host (1 skip) e conferência no navegador (etapas, reconexão, "API indisponível"); 503 por timeout e `start()` repetido do broker sem teste real.
- Ferramenta manual: `explant-web/test-api.html`, além de `curl` na Function URL ou no emulador local. Executar a Lambda sem Docker: `kb-python-lambda`.

## Ferramentas propostas (Hipótese — confirmar com o usuário antes de adicionar)
- Backend: `pytest` em `proj-lambda/tests/`, com `requests` mockado (resposta da NASA em fixture JSON). AquaCrop real só em teste lento marcado.
- Frontend: funções globais em scripts de navegador, sem módulos. Testar exige extrair a lógica pura (score, sanitize, validação) ou carregar o script num contexto isolado (`node --test` + `vm`). Decidir em change própria.

## Verificação manual padrão
1. `curl -XPOST <url> -H 'content-type: application/json' -d '{"regiao":60,"dt_i":"2024-10-15","dt_f":"2025-03-15","daily":false}'`, depois conferir status e campos (`kb-api-contract`).
2. `cd explant-web && python3 proxy.py`, abrir `http://localhost:8001/index.html`, simular e conferir gráfico, score e conquistas.

## Riscos de domínio que puxam P0
- Contrato público da API (nomes, unidades, status de erro).
- Cálculo da simulação: ET0, agregação e `efic`/`prod` (`kb-nasa-power`, `kb-aquacrop`).
- Fórmula do score e conquistas (`kb-scoring`).
- Sincronia do catálogo de regiões (`kb-region-catalog`).
- Falha da NASA ou da Lambda e o fallback de dados falsos do cliente (`kb-frontend-js`).
- Validação antecipada e -999 → 502 (`kb-api-contract`); `scripts/sync_regions.py --check` (`kb-region-catalog`).
- Verificações sem navegador: handler direto em Python (monkeypatch p/ -999) e funções do `app.js` no Node (`vm`).
- Abuso de custo da Function URL pública (`kb-security`).
