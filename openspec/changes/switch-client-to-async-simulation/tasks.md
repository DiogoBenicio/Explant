# Tasks

## 1. Cliente

- [ ] 1.1 [frontend] `apiBaseUrl` relativo e `enviarPedido()` com timeout de 15 s e a política de novas tentativas atual; verificar manualmente os cenários "Erro 503 temporário", "Erro não recuperável" e "Timeout" (gateway com falha injetada)
- [ ] 1.2 [frontend] `acompanhar()` com `EventSource`, mapa de status, botão desabilitado, `aria-live` e cronômetro de 200 s; verificar manualmente os cenários "Etapas visíveis", "Conclusão", "Conexão de eventos cai", "Espera longa não repete o pedido" e "Sem resposta em 200 s"
- [ ] 1.3 [frontend] Mensagens de falha por motivo e regra de demonstração; verificar manualmente os cenários "Parâmetros inválidos" e "Clima indisponível"

## 2. Verificação e documentação

- [ ] 2.1 [testes] Verificação ponta a ponta pela página em `http://localhost:<EXPLANT_HTTP_PORT>/` com o compose completo: simulação real até o resultado, score e conquistas atualizados, e nenhuma requisição à porta 8001 ou à Function URL na aba Rede; registrar o resultado no fim deste arquivo
- [ ] 2.2 [docs] README: como abrir o jogo pelo nginx e nota de que o proxy local fica só para o modo antigo; verificar seguindo o passo a passo

## 3. Atualizar micro skills

- [ ] 3.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
