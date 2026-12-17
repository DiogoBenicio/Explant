---
name: kb-frontend-js
description: Mapa do código em explant-web/ (scripts globais sem build), chaves de localStorage, como rodar e armadilhas. Regras nas specs simulation-client e audio-feedback.
---

# Frontend (código)

Fontes: `openspec/specs/simulation-client/spec.md` e `audio-feedback/spec.md` (**donas** do comportamento), `openspec/config.yaml` (stack), `explant-web/`

## Mapa
- `index.html` carrega Chart.js (CDN), `regions.js` (gerado), `app.js`, `farm.js`, nessa ordem; tudo é global.
- `app.js` (localize por nome; linhas mudam): `APP_CONFIG`, áudio, `ACHIEVEMENTS`, `populateRegions` (usa `regions` de `regions.js`, ver `kb-region-catalog`), `enviarPedido`, `acompanhar`, `computeScore` (`kb-scoring`), `renderChart`, `validateInputs`, `onSimulate`, `init`.
- `farm.js`: ver `kb-farm-game`. `test-api.html`: testador manual da API.
- Chaves do `localStorage`: `ex_bestScore`, `ex_achievements`, `ex_audioEnabled`.

## Fluxo assíncrono
- `enviarPedido` faz `POST /api/simulations` (202 `{id}`); `acompanhar(id)` abre `EventSource` em `/api/simulations/{id}/events`, reabre em queda e espera até `LIMITE_ESPERA_MS` = 200 s (acima do `SIMULATION_SAGA_TIMEOUT_S` 180: subir um exige subir o outro).
- Mudou da Lambda: sem retentativas nem proxy 8001 (a página por lá mostra "API indisponível"); 400 não cai mais na demonstração.
- Testes: `node explant-web/tests/{envio,acompanhar,desfecho}.test.js` (`app.js` em `vm`, `fetch`/`document` falsos).

## Rodar
`cd explant-web && python3 proxy.py` → `http://localhost:8001/index.html` (o proxy serve os arquivos e o `/api-proxy`; ver `kb-deploy`).

## Armadilhas
- `APP_CONFIG.apiBaseUrl` está fixo no proxy local: não há configuração para produção.
- O fallback de **dados falsos** quando a API falha é **dono deste fato** (citado em `kb-scoring` e `kb-testing`). O resultado de fallback leva `isDemo: true`: `onSimulate` mostra o selo `#demoBadge` e não atualiza melhor score nem conquistas.
- Status final = partes unidas por " | " (aviso de demo, dicas, resumo da temporada).
- `test-api.html` não deve enviar `Access-Control-Allow-Origin` na requisição.
- `debugLog` usa `innerHTML` com dados da resposta: risco descrito em `kb-security`.
- O rótulo "Altura da raiz" no gráfico: o dado é a profundidade da raiz.
- Mudar a ordem dos `<script>` quebra o `farm.js`.
