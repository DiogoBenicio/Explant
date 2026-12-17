# Design

## Context

Ver proposal.md — Why. Hoje `explant-web/app.js` faz um `fetch` com `APP_CONFIG.apiBaseUrl = "http://localhost:8001/api-proxy"`, timeout de 120 s e até 3 novas tentativas (`callApiWithRetries`, com `noRetry` para erro HTTP definitivo); qualquer falha final cai nos dados de demonstração (`isDemo`), inclusive 400. O `#status` não tem `aria-live` e o botão de simular nunca é desabilitado. O contrato novo está nas specs `api-gateway` e `simulation-saga` e no D4 de `add-async-simulation-saga` (change 6). O nginx já serve `explant-web/` em `/` (volume `./explant-web:/usr/share/nginx/html:ro`) e repassa `/api/` e o SSE (`^/api/.+/events$`, sem buffer, 15 min), com limite de `EXPLANT_RATE_LIMIT_POR_MIN` (padrão 60/min por IP, burst 20). O front não tem build; scripts globais (kb-frontend-js).

## Goals / Non-Goals

**Goals:** mudança mínima e localizada no fluxo de chamada; o resto (exibição, score, fazendinha) intocado.

**Non-Goals:** framework ou build no front; retomar a simulação depois de recarregar a página (ela continua no servidor e é abandonada); chave de idempotência no POST (o contrato da change 6 não tem).

## Decisions

1. **`apiBaseUrl` relativo** (`/api/simulations`): funciona em qualquer porta do nginx, sem CORS. `mode: 'cors'` deixa de ser necessário.
2. **Envio separado da espera.** `enviarPedido()` mantém a política de novas tentativas atual (`noRetry`, `Retry-After`), com timeout de 15 s. `acompanhar(eventosUrl)` usa `EventSource` nativo:
   - queda de rede: o navegador reconecta sozinho com `Last-Event-ID` (o gateway não repete eventos);
   - fechamento definitivo (`readyState === CLOSED`, que o `EventSource` faz em resposta não 200 ou sem `text/event-stream`, como o 502 JSON do nginx ou um 404): o cliente abre um novo `EventSource` a cada 3 s, sem POST novo; o gateway envia o estado atual ao conectar (D4 da change 6), e isso também cobre a corrida de abrir o SSE antes de a projeção conhecer o `id`;
   - evento final (`completed`/`failed`): `close()` imediato, senão o `EventSource` reconectaria em laço depois que o servidor fecha;
   - cronômetro único de 200 s desde o 202 encerra tudo como `tempo_esgotado` (acima dos 180 s padrão da saga).
3. **Estado monotônico no cliente.** Ordem `recebida < clima_solicitado < simulando`; estado que não avança é ignorado, e estados finais vindos em `status` (`concluida`, `falhou`) não mudam o texto (o desfecho vem de `completed`/`failed`). Assim, reconexão e reabertura não repetem nem regridem mensagens.
4. **Mapa de status e motivos** num objeto constante (mensagens da spec), para o texto ficar num lugar só. Motivo desconhecido → texto de `erro_interno`.
5. **Resultado** do `completed` já vem no formato do corpo de sucesso atual e entra na mesma função de exibição usada hoje; não há conversão.
6. **Desfecho por classe de falha.** Erro de validação (400 no envio ou `parametros_invalidos`) mostra o `error` em estilo de erro, sem demonstração e sem tocar no progresso. As demais falhas (envio esgotado, outro status de erro, `clima_indisponivel`, `tempo_esgotado`, `erro_interno`) seguem a regra de demonstração; o aviso vira "<mensagem do motivo> Usando dados simulados." quando há motivo, e continua "Usando dados simulados (API indisponível)" em falha de comunicação. Isso fecha a decisão pendente registrada em `fix-client-error-handling` (4xx de validação caía na demonstração).
7. **Acessibilidade**: o `#status` ganha `aria-live="polite"` e `role="status"`; o botão fica `disabled` do clique até o desfecho (em `finally`, inclusive quando `validateInputs` falha).

### Alternativas para acompanhar o resultado (D2)

| Opção | Custo | Risco | Operação | Aderência |
|---|---|---|---|---|
| **`EventSource` (escolhida)** | baixo, nativo | fechamento definitivo em resposta não 200, tratado com reabertura | conexão visível na aba Rede | usa o contrato SSE da change 6 |
| Polling de `GET /api/simulations/{id}` a cada 2 s | baixo | 30 req/min por aba, metade do limite de 60/min por IP; atraso de até 2 s por etapa | ruído no log e no limite da borda | ignora o SSE |
| `fetch` com leitura de stream | médio (parser SSE próprio) | reconexão e `Last-Event-ID` à mão | igual ao SSE | nenhum ganho sem build |

Critério decisivo: aderência ao contrato e custo; a reabertura a cada 3 s (≤ 20/min) cabe no limite da borda.

## Risks / Trade-offs

- [Página aberta pelo proxy antigo na porta 8001] → o `SimpleHTTPRequestHandler` não tem `do_POST`; o POST a `/api/simulations` termina sem resposta válida (falha de rede ou 5xx), esgota as tentativas e cai na demonstração. Dono: tarefa 2.2 (README indica o endereço do nginx) e cenário "API indisponível".
- [POST não idempotente com novas tentativas] → se a tentativa expira em 15 s mas o gateway aceitou, a nova tentativa cria uma segunda simulação e a primeira fica órfã (só custa processamento; o 202 leva < 200 ms, então é raro). Aceito nesta change; chave de idempotência fica para uma change do gateway.
- [Formato do evento SSE] → resolvido: a change 6 fixou `event: status` com `data: {"status": "<estado>"}` e `id: <seq>`, `completed` com o corpo de sucesso da Lambda e `failed` com `{error, motivo}` (+ `datas_ausentes`); o cliente ignora campos extras. Dono: change 6 (requisito "Formato dos eventos SSE") (`openspec-update-change`) antes da tarefa 1.2; conferido de novo na 2.1.
- [SSE aberto antes de a projeção conhecer o `id`] → reabertura a cada 3 s (D2) cobre 404 ou erro transitório. Dono: tarefa 1.2.
- [Saga com `SIMULATION_SAGA_TIMEOUT_S` acima de 200 s] → o cliente desiste antes da saga. Aceito: o padrão é 180 s; mudar um exige mudar o outro (nota no README na 2.2).
- [Conflito com `fix-client-error-handling` nos requisitos de demonstração e mensagem final] → o código dela já está na árvore; esta change modifica os dois requisitos a partir do texto daquela. Dono: sessão principal, que arquiva `fix-client-error-handling` antes de arquivar esta (ordem obrigatória no archive).

Risco máximo P1 (progresso poluído por demonstração, regressão do fluxo de exibição); sem P0, sem plano de `bmad-tea-test-design`.

## Migration Plan

Ordem com as changes abertas:
1. O apply desta change pode começar em paralelo à change 6, contra o contrato do design dela; as tarefas 1.x verificam com `fetch` e `EventSource` falsos.
2. A tarefa 2.1 (ponta a ponta) só roda depois da tarefa 3.1 da change 6 (simulação real pela borda).
3. Archive: `fix-client-error-handling` → `add-async-simulation-saga` → esta.

Rollback: reverter o commit volta o `apiBaseUrl` ao proxy da 8001; a Lambda e o `proxy.py` seguem intactos.
