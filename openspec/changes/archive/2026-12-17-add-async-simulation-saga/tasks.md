# Tasks

## Ordem e agrupamento

Cada bloco tem um dono de arquivos, e blocos diferentes não editam os mesmos arquivos.
- **Antes do apply:** 0.1, na sessão principal.
- **A** (`services/explant-shared/`), sequencial: 0.2 → 0.3. Bloqueia todos os outros blocos.
- **Depois de A, em paralelo:**
  - **B** (`services/explant-simulation-worker/` e `docker-compose.yml`): 1.1 ∥ 1.2, depois 1.3 → 1.4;
  - **C** (`services/explant-projector-worker/`): 2.1;
  - **D** (`services/explant-gateway-api/`): 2.2 → 2.3.
- **Depois de B, C e D:** 3.1, depois 3.2 (README e `config.yaml`), por último 4.1.
- `docker-compose.yml` só é editado em 1.1, inclusive as variáveis do gateway. `README.md` só em 3.2.

## 0. Pré-requisitos

- [x] 0.1 [docs] Antes do apply: linha `simulation-saga` → `kb-aquacrop`, `kb-messaging`, `kb-services` no mapa do `CLAUDE.md` e a capability em `openspec/config.yaml` (D7); verificar com `.claude/scripts/check-agent-system.sh` com código 0
- [x] 0.2 [backend] Contratos `simulation.run`, `simulation.status_changed`, `simulation.completed` e `simulation.failed` v1 em `explant_shared/contratos.py` (D0); verificar com testes de `validar` para payload válido, campo extra e `motivo` fora da lista
- [x] 0.3 [backend] Prefetch opcional por assinante no `Consumidor` (D3), com padrão igual ao atual; verificar com a suíte de `explant-shared` sem alteração e um teste de integração com prefetch 2 (no máximo 2 mensagens sem confirmação)

## 1. Worker de simulação

- [x] 1.1 [backend] Tirar `explant-simulation-worker` do profile `pendente`, com imagem própria (aquacrop, numpy e pandas fixados iguais à Lambda), `regions.json` copiado de `proj-lambda/`, migração Alembic do schema `simulacao` (saga, outbox, inbox) e `SIMULATION_SAGA_TIMEOUT_S` também no gateway do compose; verificar com `docker compose config` e o serviço saudável no compose
- [x] 1.2 [backend] Extrair o modelo para `modelo.py` (D1), recebendo a série do `climate.series.ready`; verificar com o teste do cenário "Equivalência com a Lambda": mesma série em `modelo.py` e em `proj-lambda` `simular_crescimento` com a NASA substituída, diferença de `prod` ≤ 1 % e mesmo número de pontos, com `daily` verdadeiro e falso
- [x] 1.3 [backend] Saga (D2): transições com outbox e relay, inbox, correlação por `causation_id`, prazo a partir do `occurred_at`, varredura de 5 s e limpeza diária de 7 dias (D6); verificar com testes dos cenários "Caminho feliz", "Região resolvida", "Correlation id repetido", "Clima não responde", "Resposta tardia", "Pedido vencido na fila", "Clima indisponível", "Clima rejeita parâmetros" e "Reentrega do pedido"
- [x] 1.4 [backend] Execução do modelo (D3): transição `simulando` em transação própria, pool de processos com `SIMULATION_CONCORRENCIA`, prefetch da fila `simulation.events`, recriação do pool quebrado e resultado descartado se a saga venceu durante a execução; verificar com testes dos cenários "Simulando visível durante o modelo", "Exceção no modelo" e "Pico de pedidos"

## 2. Gateway e projeção

- [x] 2.1 [backend] Projector: migração `0005` com `leitura.simulacao`, ligação `simulation.#`, regra por `seq` em que o estado final não regride (D5) e retenção de 7 dias (D6); verificar com testes dos cenários "Simulação concluída projetada", "Transição fora de ordem" e "Retenção das simulações"
- [x] 2.2 [backend] `POST /api/simulations` e `GET /api/simulations/{id}` (D4): validação com o `regions.json` copiado na imagem do gateway, recibo `gateway.simulacao_pedido` na mesma transação da outbox, leitura de estado em quatro passos e limpeza de 7 dias; verificar com testes dos cenários "Pedido aceito", "Região fora do catálogo", "Região que não é inteiro", "Fim do período não fechado", "Período longo demais", "Simulação concluída", "Consulta logo após o 202", "Pedido sem resposta do serviço de simulação" e "Simulação desconhecida", além de um teste por regra de validação do `lambda_handler` com a mesma mensagem
- [x] 2.3 [backend] SSE (D4): fila exclusiva temporária, formato `event`/`id`/`data`, leitura inicial do estado, `Last-Event-ID`, descarte de `seq` repetido, consulta de segurança de 2 s, comentário de vida de 15 s e fechamento no final ou no prazo + 30 s; verificar com testes dos cenários "Acompanhar até o fim", "Formato dos eventos", "Eventos antes da projeção", "Simulação já terminada", "Reconexão" e "SSE de simulação desconhecida"
- [x] 2.4 [backend] Limite de simulações em andamento por IP (D4, revisão): `ip_hash` no recibo (migração `0003`), contagem antes de aceitar, 429 acima de `SIMULATION_MAX_EM_ANDAMENTO_POR_IP` e variável no compose/.env.example; verificar com testes dos cenários "Simulações demais em andamento", "Vaga liberada" e "Conexões SSE demais"

## 3. Verificação e documentação

- [x] 3.1 [testes] Verificação integrada pela borda (nginx): `curl -N` no SSE de uma simulação real até o `completed`, 202 medido em menos de 200 ms, e `prod` da região 60 (2024-10-15 a 2025-03-15) comparado com `proj-lambda` executado localmente com a NASA real (sem AWS); registrar o resultado no fim deste arquivo
- [x] 3.2 [docs] README (rotas de simulação assíncrona com exemplo de curl, formato dos eventos SSE, limites de período e variáveis `SIMULATION_*`) e `config.yaml` (componentes: o simulation-worker deixa de ser pendente); verificar executando os exemplos

## 4. Atualizar micro skills

- [x] 4.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas (a `kb-aquacrop` cita o modelo nos dois lugares; `kb-messaging` ganha os contratos `simulation.*` e o prefetch por assinante); verificar com .claude/scripts/check-agent-system.sh com código 0

## Resultado da verificação (2026-12-17, compose local)

- Unitários e integração: biblioteca 105 + 16 (1 skip: resiliência orquestrada no host), projector 13, gateway 164, worker 24 (inclui "Pico de pedidos" com RabbitMQ real), climate 78.
- Equivalência (1.2): `modelo.py` e `proj-lambda` com a mesma série, região 60, `daily` verdadeiro e falso: mesmo número de pontos e `prod` dentro de 1 %. AquaCrop: 0,28 s para 152 dias.
- Borda (3.1): `202` em 19 ms; `curl -N` no SSE até o `completed`. A região 60 (2024-10-15 a 2025-03-15) deu `prod` 2,25, 132 pontos e solo idêntico ao da `proj-lambda` local com a NASA real.
- SSE: `Last-Event-ID: 2` reenvia só o `completed`, `Last-Event-ID: 4` fecha sem emitir nada e a fila `gateway.sse.*` existe no broker. Com o worker parado: `recebida` e, aos 210 s, `failed`/`tempo_esgotado`. Ao religar, a saga fecha o pedido vencido na fila (seq 1 e 2).
- Limites: a 11ª conexão SSE do mesmo IP leva 429 na borda; a 4ª simulação em andamento do mesmo IP leva 429 `Muitas simulações em andamento`.
- README (3.2): os exemplos de curl rodaram do início ao fim.
- Revisão (`reviewer`): 14 achados, com patches nos itens 1, 2, 3, 6 a 11 e 13, e o item 14 virou a 2.4. O item 4 não procede, porque o prefetch dá concorrência real. O item 5 ficou como custo aceito no D3.

## Lacunas de contexto

- Gate (architect), resolvido: o FastStream 0.7.9 aceita `channel=Channel(prefetch_count=n)` por assinante; o teste de integração mediu 2 handlers simultâneos com prefetch 2.
- Gate (architect), medido: o AquaCrop no container leva 0,28 s para 152 dias (`daily` verdadeiro) e 0,25 s (falso); 400 dias fica na ordem de 1 s, longe dos 180 s.
- 2.2 (backend): `kb-services` não cita que o gateway lê `regions.json` (copiado pelo Dockerfile) nem a tabela `gateway.simulacao_pedido` (migração `0002`).
- 1.1 (backend): imagem do simulation-worker em `python:3.11-slim` porque `numpy==1.23.5` (igual à Lambda) não tem wheel para 3.12; `explant-shared` exige `>=3.12` e é instalado com `--ignore-requires-python` (não validado em build). Rever o `requires-python` do shared; `kb-services` diz 8 containers, agora são 9.
- 2.3 (backend): `kb-services`/`kb-messaging` não citam que o gateway agora tem assinante próprio (fila exclusiva `gateway.sse.<uuid>`, fora de `declarar_topologia`, `broker.start()` chamado em `_conectar_broker`) nem `app/sse.py`. Não verificado com broker real que `ACK_FIRST` + exclusiva funciona após reconexão do broker (a fila exclusiva some com a conexão; o FastStream a redeclara).
- 1.3, resolvido na revisão: o pedido vencido publica `recebida` (seq 1) + `failed` (seq 2), registrado no design (D2).
- 1.4: o `Consumidor` mantém a conexão do banco (transação da inbox) aberta durante o modelo; o engine do worker usa o pool padrão do SQLAlchemy (5 + 10), suficiente para prefetch 2, mas conferir se `SIMULATION_CONCORRENCIA` alto exigir `pool_size` maior.
- 1.4, resolvido na revisão: só a `ParametroInvalido` de `modelo.py` vira `parametros_invalidos`, e qualquer outra exceção vira `erro_interno` (D3). A `kb-aquacrop` deve citar isso.
- 2.3 (patches da revisão, backend): item 9 verificado: `registrar_assinatura` roda uma vez em `iniciar()`, fora do laço de `_conectar_broker`; repetir `connect()`+`start()` não duplica a assinatura (teste unitário com broker falso), mas não foi validado com broker real que `start()` repetido depois de falha parcial é seguro no FastStream. Falta o `SIMULATION_SSE_MAX_CONEXOES` (padrão 200) no compose do gateway, a cargo do coordenador.
- 1.1 (sessão): o build do worker só resolve com `pip install --only-binary=:all:` (sem isso o pip recua até um pandas sem wheel e tenta compilar sem g++); fica numpy 1.23.5, pandas 2.3.3, aquacrop 3.0.11.
