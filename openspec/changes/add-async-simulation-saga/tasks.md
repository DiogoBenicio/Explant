# Tasks

## 1. Worker de simulação

- [ ] 1.1 [backend] Tirar `explant-simulation-worker` do profile `pendente`, com imagem própria (aquacrop fixado igual à Lambda) e `regions.json` copiado de `proj-lambda/`; verificar com o serviço saudável no compose
- [ ] 1.2 [backend] Extrair o modelo para `modelo.py` (D1), recebendo a tabela climática; verificar com o teste do cenário "Equivalência com a Lambda" (diferença de `prod` ≤ 1 %)
- [ ] 1.3 [backend] Saga (D2): schema `simulacao`, transições com outbox, inbox e varredura de prazo; verificar com testes dos cenários "Caminho feliz", "Região resolvida", "Clima não responde", "Resposta tardia", "Clima indisponível", "Exceção no modelo" e "Reentrega do pedido"
- [ ] 1.4 [backend] Pool de processos com `SIMULATION_CONCORRENCIA` e `prefetch` (D3); verificar com o teste do cenário "Pico de pedidos"

## 2. Gateway e projeção

- [ ] 2.1 [backend] Projector: `leitura.simulacao` com regra de estado final que não regride (D5); verificar com testes dos cenários "Simulação concluída projetada" e "Transição fora de ordem"
- [ ] 2.2 [backend] `POST /api/simulations` e `GET /api/simulations/{id}` (D4); verificar com testes dos cenários "Pedido aceito", "Região fora do catálogo" e "Simulação concluída"
- [ ] 2.3 [backend] SSE com fila temporária, leitura inicial da projeção, `Last-Event-ID` e consulta de segurança (D4); verificar com testes dos cenários "Acompanhar até o fim", "Simulação já terminada" e "Reconexão"

## 3. Verificação e documentação

- [ ] 3.1 [testes] Verificação integrada pela borda (nginx): `curl -N` no SSE de uma simulação real, até o `completed`, e 202 medido em menos de 200 ms; registrar o resultado no fim deste arquivo
- [ ] 3.2 [docs] README (rotas de simulação assíncrona com exemplo de curl e SSE), `config.yaml` e mapa do CLAUDE.md com `simulation-saga` (D6); verificar executando os exemplos e com `.claude/scripts/check-agent-system.sh` com código 0

## 4. Atualizar micro skills

- [ ] 4.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
