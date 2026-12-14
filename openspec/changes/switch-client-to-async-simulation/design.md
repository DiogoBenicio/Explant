# Design

## Context

Ver proposal.md — Why. Hoje `explant-web/app.js` faz um `fetch` com `APP_CONFIG.apiBaseUrl = "http://localhost:8001/api-proxy"`, timeout de 120 s e até 3 novas tentativas. O contrato novo está nas specs `api-gateway` e `simulation-saga` (change 6). O front não tem build; scripts globais (kb-frontend-js).

## Goals / Non-Goals

**Goals:** mudança mínima e localizada no fluxo de chamada; o resto (exibição, score, fazendinha) intocado.

**Non-Goals:** framework ou build no front.

## Decisions

1. **`apiBaseUrl` relativo** (`/api/simulations`): funciona em qualquer porta do nginx, sem CORS.
2. **Envio separado da espera**: `enviarPedido()` mantém a política de novas tentativas atual (com timeout de 15 s); `acompanhar(eventosUrl)` usa `EventSource` nativo, que reconecta sozinho com `Last-Event-ID` (o gateway não repete eventos). Cronômetro de 200 s para o caso sem evento final.
3. **Mapa de status e motivos** num objeto constante (mensagens da spec), para o texto ficar num lugar só.
4. **Resultado** do `completed` já vem no formato do corpo de sucesso atual e entra na mesma função de exibição usada hoje; não há conversão.
5. **Acessibilidade**: o elemento de status ganha `aria-live="polite"` e `role="status"`, se ainda não tiver.

## Risks / Trade-offs

- [Página aberta pelo proxy antigo na porta 8001] → `/api/simulations` responde 404 e entra na regra de erro; o README passa a indicar o endereço do nginx.
- [Conflito com `fix-client-error-handling` nos requisitos de demonstração] → esta change depende do arquivamento dela e só referencia o requisito, sem modificá-lo.
