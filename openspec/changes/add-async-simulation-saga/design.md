# Design

## Context

Ver proposal.md — Why. Base de mensageria de `add-async-backbone` e série climática de `add-climate-daily-series`. O código do modelo está em `proj-lambda/lambda_function.py` (`simular_crescimento`, `interpretar_agua`, agregação dos resultados), e o catálogo de regiões em `proj-lambda/regions.json` (fonte única, spec region-catalog).

## Goals / Non-Goals

**Goals:** saga observável e à prova de reentrega; resultado igual ao da Lambda; SSE confiável com reconexão.

**Non-Goals:** desligar ou alterar a Lambda; cancelamento.

## Decisions

### D1. Reuso do modelo sem tocar na Lambda
A lógica do AquaCrop é extraída para `services/explant-simulation-worker/explant_simulation/modelo.py`, recebendo a tabela climática pronta (MinTemp, MaxTemp, Precipitation, ReferenceET, Date) em vez de buscar a NASA. A Lambda fica intacta. O `regions.json` é copiado na imagem a partir de `proj-lambda/` (contexto de build na raiz). Versões fixadas iguais às da Lambda: `aquacrop==3.0.11`, `numpy==1.23.5`, `pandas>=2.0.0`.
- Alternativa descartada: importar `proj-lambda` como pacote, que acopla os dois deploys.
- Alternativa descartada: mover o código e fazer a Lambda importar, o que mexe num componente em produção fora do escopo.

### D2. Saga orquestrada
Tabela `simulacao.saga (id, status, parametros jsonb, correlation_id, prazo, criado_em, atualizado_em, resultado jsonb, erro jsonb)`. Cada transição numa transação junto com a outbox:

| De | Gatilho | Para | Publica |
|---|---|---|---|
| — | `simulation.run` | `recebida` → `clima_solicitado` | `status_changed` ×2, `climate.series.build` |
| `clima_solicitado` | `climate.series.ready` | `simulando` → `concluida` | `status_changed`, `completed` |
| `clima_solicitado` | `climate.series.failed` | `falhou` | `failed` |
| qualquer não final | prazo vencido | `falhou` (`tempo_esgotado`) | `failed` |

Mensagem para saga em estado final é confirmada e ignorada (cenário "Resposta tardia"). O vencimento é checado por varredura a cada 5 s (`SELECT ... WHERE prazo < now() AND status NOT IN finais FOR UPDATE SKIP LOCKED`).

### D3. Execução do modelo e concorrência
O AquaCrop é CPU-bound e síncrono, então roda num `ProcessPoolExecutor` com `SIMULATION_CONCORRENCIA` processos. O consumidor usa `prefetch` igual à concorrência, e os pedidos excedentes esperam no broker.

### D4. Gateway: pedido, estado e SSE
- **Validação:** repete a da simulation-api (mesmas mensagens), com o catálogo lido do mesmo `regions.json`.
- **Pedido:** gera o `id` (UUID), grava a outbox (`gateway.outbox`) com `simulation.run` e responde 202. O gateway não guarda estado próprio da simulação.
- **SSE:** cada réplica do gateway tem uma fila exclusiva e temporária ligada a `simulation.*`, e distribui em memória para as conexões abertas daquele `id`.
- **Corrida da conexão:** ao abrir a conexão, o gateway lê a projeção primeiro. Se já estiver em estado final, emite e fecha; senão, envia o estado atual e segue com os eventos.
- **Reconexão:** o `id` do evento SSE é o número da transição (1, 2, 3...). Com `Last-Event-ID`, eventos de número menor ou igual não são reenviados.
- **Rede de segurança:** consulta à projeção a cada 2 s, para o caso de um evento perdido na fila temporária.

### D5. Projeção
`leitura.simulacao (id, status, transicoes jsonb, resultado jsonb, erro jsonb, occurred_at)`, com upsert e a regra "estado final não regride" (cenário "Transição fora de ordem").

### D6. Sistema de agentes
Mapa: `simulation-saga` → `kb-aquacrop`, `kb-messaging`, `kb-services`. A `kb-aquacrop` passa a citar os dois lugares do modelo (Lambda e worker).

## Risks / Trade-offs

- [Divergência futura entre o modelo da Lambda e o do worker] → teste de equivalência (cenário "Equivalência com a Lambda") roda nos dois; a change que desligar a Lambda elimina a duplicação.
- [Fila temporária do gateway perde eventos num reinício] → leitura da projeção ao conectar e consulta a cada 2 s.
- [AquaCrop pesado bloqueia o loop assíncrono] → pool de processos (D3).
- [Imagem grande, com AquaCrop e numpy] → imagem separada só para o worker de simulação.

**Plano de testes por risco:**
- **P0:**
  - reentrega de `simulation.run` sem modelo duplo;
  - timeout e resposta tardia;
  - equivalência com a Lambda.
- **P1:**
  - SSE fim a fim, já terminada e reconexão;
  - falhas com motivo;
  - concorrência máxima.
- **P2:**
  - 202 em menos de 200 ms.

## Migration Plan

Tirar `explant-simulation-worker` do profile `pendente`. A rota nova não substitui nada: o front continua na Lambda até a change 7. Rollback: reverter o commit (remove as rotas do gateway) e voltar o worker ao profile. Só tirar o worker não basta, porque os pedidos ficariam na fila sem ninguém para consumi-los.
