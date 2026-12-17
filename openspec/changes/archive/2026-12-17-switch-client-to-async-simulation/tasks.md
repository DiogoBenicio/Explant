# Tasks

Pré-requisitos: as tarefas 1.x podem começar em paralelo à `add-async-simulation-saga`, contra o contrato do design dela (D4). A 1.2 espera a sessão fixar na change 6 o formato dos dados do evento `status` (ver design, riscos). A 2.1 só roda depois da tarefa 3.1 da change 6. Archive só depois de `fix-client-error-handling` e `add-async-simulation-saga` arquivadas.

## 1. Cliente

- [x] 1.1 [frontend] Envio (D1, D2): `apiBaseUrl` relativo `/api/simulations`, `enviarPedido()` com timeout de 15 s e a política de novas tentativas atual, 400 exibindo o `error` do corpo sem demonstração e sem tocar no progresso (D6); verificar com `fetch` falso (Node ou console) os cenários "Erro 503 temporário", "Erro não recuperável" e "Timeout"
- [x] 1.2 [frontend] Acompanhamento (D2, D3, D7): `acompanhar()` com `EventSource`, `close()` no evento final, reabertura a cada 3 s em fechamento definitivo, estado monotônico, cronômetro de 200 s, botão desabilitado até o desfecho e `#status` com `aria-live="polite"` e `role="status"` em `index.html`; verificar com `EventSource` falso os cenários "Etapas visíveis", "Conclusão", "Conexão de eventos cai", "Conexão de eventos recusada", "Espera longa não repete o pedido" e "Sem resposta em 200 s"
- [x] 1.3 [frontend] Desfecho (D4, D6): mapa de motivos, regra de demonstração por classe de falha e aviso com o motivo na mensagem final; verificar com eventos falsos os cenários "Parâmetros inválidos", "Clima indisponível", "Motivo desconhecido", "Demonstração", "Demonstração após falha da simulação", "Resultado real com dicas", "Progresso preservado" e "Erro de validação sem demonstração"

## 2. Verificação e documentação

- [x] 2.1 [testes] Verificação ponta a ponta pela página em `http://localhost:<EXPLANT_HTTP_PORT>/` com o compose completo: cenários "Etapas visíveis", "Conclusão" e "Página completa" com simulação real, score e conquistas atualizados; "Conexão de eventos recusada" reiniciando o gateway no meio da simulação; "API indisponível" com o gateway parado e com a página aberta pela porta 8001; nenhuma requisição à porta 8001 ou à Function URL na aba Rede no caminho feliz; registrar o resultado no fim deste arquivo
- [x] 2.2 [docs] README: como abrir o jogo pelo nginx, nota de que o proxy local fica só para o modo antigo e de que o limite de 200 s do cliente acompanha `SIMULATION_SAGA_TIMEOUT_S`; verificar seguindo o passo a passo

## 3. Atualizar micro skills

- [x] 3.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
- 1.1: `acompanhar(id)` é um stub que lança até a 1.2; enquanto isso, toda simulação aceita cai na demonstração. Teste: `node explant-web/tests/envio.test.js` (app.js em `vm` com `fetch`/`document` falsos).
- `kb-frontend-js` desatualizada: `callApiWithRetries` virou `enviarPedido`; 400 não cai mais na demonstração (retro 3.1).

## Resultado da verificação

- 2.2, verificado: com `docker compose up -d`, `http://localhost:8080/` responde 200 e o `app.js` servido usa `/api/simulations`.
- 2.1, verificado pelo usuário em 2026-12-17: a página em `http://localhost:8080/` funciona com o compose completo (simulação real pelo gateway e SSE).
