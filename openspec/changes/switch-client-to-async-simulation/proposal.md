# Proposal

## Why

Com a simulação assíncrona pronta no gateway (change 6), o front pode deixar a chamada bloqueante à Lambda (via proxy CORS local), com timeout de 120 s, e passar ao modelo `202` + SSE. O jogador vê o progresso real ("Buscando clima...", "Simulando..."), e a página e a API ficam na mesma origem atrás do nginx. É o primeiro acoplamento do Explant original à arquitetura nova.

## What Changes

**Must**
- O cliente envia o pedido a `/api/simulations` (mesma origem, pelo nginx) e acompanha o resultado pelo SSE indicado na resposta `202`.
- As novas tentativas passam a valer só para o envio do pedido (timeout curto de 15 s por tentativa), não para a espera do resultado.
- Status de progresso por etapa da saga, em região `aria-live`, com o botão de simular desabilitado enquanto a simulação roda.
- Mensagens por motivo de falha da saga. Falha não recuperável (`parametros_invalidos`) não cai nos dados de demonstração; as demais seguem a regra atual de API indisponível.

**Should**
- Espera máxima de 200 s pelo resultado (acima do timeout da saga), tratada como tempo esgotado.

**Could**
- Nada.

Não altera o contrato público da simulation-api; o cliente passa a usar o contrato do gateway.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `simulation-client`: forma de chamar a simulação (pedido + SSE), política de novas tentativas, progresso e falhas assíncronas.

## Impact

- Muda: `explant-web/app.js` (configuração `apiBaseUrl`, envio, SSE e status) e `explant-web/index.html` (região `aria-live`, se ainda não houver).
- A página passa a ser aberta pelo nginx (`http://localhost:<EXPLANT_HTTP_PORT>/`). Aberta pelo proxy antigo (porta 8001), a chamada falha e segue a regra de demonstração.
- Depende de `add-async-simulation-saga` e do arquivamento de `fix-client-error-handling` (que altera os requisitos de demonstração e status final).

## Fora de escopo

- Remover `explant-web/proxy.py`, a capability `cors-proxy` e a Lambda (change própria, depois desta).
- `test-api.html`, que continua testando a Function URL.
- Score, conquistas e fazendinha (sem mudança).

## Métrica de sucesso

Com o compose de pé, uma simulação pela página mostra as etapas "Na fila", "Buscando clima" e "Simulando" e exibe o resultado. Nenhuma requisição vai ao proxy da porta 8001 nem à Function URL (conferido na aba Rede).
