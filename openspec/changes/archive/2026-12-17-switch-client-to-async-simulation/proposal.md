# Proposal

## Why

Com a simulação assíncrona pronta no gateway (change 6), o front pode deixar a chamada bloqueante à Lambda (via proxy CORS local), com timeout de 120 s, e passar ao modelo `202` + SSE. O jogador vê o progresso real ("Buscando clima...", "Simulando..."), e a página e a API ficam na mesma origem atrás do nginx. É o primeiro acoplamento do Explant original à arquitetura nova.

## What Changes

**Must**
- O cliente envia o pedido a `/api/simulations` (mesma origem, pelo nginx) e acompanha o resultado pelo SSE indicado na resposta `202`.
- As novas tentativas passam a valer só para o envio do pedido (timeout curto de 15 s por tentativa), não para a espera do resultado.
- Status de progresso por etapa da saga, em região `aria-live`, com o botão de simular desabilitado enquanto a simulação roda.
- Mensagens por motivo de falha da saga. Erro de validação (400 no envio ou `parametros_invalidos`) mostra o erro e não cai nos dados de demonstração; as demais falhas seguem a regra de demonstração, com o motivo no aviso.
- Reconexão do acompanhamento sem novo pedido, inclusive quando a conexão de eventos é recusada.

**Should**
- Espera máxima de 200 s pelo resultado (acima do timeout da saga), tratada como tempo esgotado.

**Could**
- Nada.

Não altera o contrato público da simulation-api; o cliente passa a usar o contrato do gateway.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `simulation-client`: forma de chamar a simulação (pedido + SSE), política de novas tentativas, progresso, falhas assíncronas, quando usar os dados de demonstração e o aviso na mensagem final.

## Impact

- Muda: `explant-web/app.js` (configuração `apiBaseUrl`, envio, SSE, status e desfecho das falhas) e `explant-web/index.html` (`#status` ganha `aria-live` e `role`).
- A página passa a ser aberta pelo nginx (`http://localhost:<EXPLANT_HTTP_PORT>/`). Aberta pelo proxy antigo (porta 8001), a chamada falha e segue a regra de demonstração.
- Depende do contrato de `add-async-simulation-saga` (o apply pode correr em paralelo; a verificação ponta a ponta espera a implementação dela) e do arquivamento de `fix-client-error-handling` antes do desta (as duas modificam os requisitos de demonstração e de mensagem final; o código dela já está na árvore).

## Fora de escopo

- Remover `explant-web/proxy.py`, a capability `cors-proxy` e a Lambda (change própria, depois desta).
- `test-api.html`, que continua testando a Function URL.
- Score, conquistas e fazendinha (sem mudança).
- Retomar a simulação depois de recarregar a página e chave de idempotência no pedido.

## Métrica de sucesso

Com o compose de pé, uma simulação pela página mostra as etapas "Na fila", "Buscando clima" e "Simulando" e exibe o resultado. Nenhuma requisição vai ao proxy da porta 8001 nem à Function URL (conferido na aba Rede).
