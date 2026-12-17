# Design

## Context

Ver proposal.md — Why. Base de mensageria de `add-async-backbone` e série climática de `add-climate-daily-series` (spec `climate-series`, arquivada). O código do modelo está em `proj-lambda/lambda_function.py` (`simular_crescimento`, `interpretar_agua`, agregação dos resultados), já com o endurecimento de `harden-simulation-api-validation`, e o catálogo de regiões em `proj-lambda/regions.json` (fonte única, spec region-catalog).

Contrato `climate.series.*` v1 como está em `explant_shared/contratos.py` e `explant-climate-worker/app/comando.py`:
- `climate.series.build` (comando, `explant.commands`, fila `climate.commands`): `{latitude, longitude, inicio, fim}`, `extra="forbid"`.
- O serviço de clima responde `climate.series.failed` com `parametros_invalidos` quando `inicio > fim`, intervalo > 400 dias (`SERIE_DIAS_MAXIMO`), `inicio < 1981-01-01` ou `fim >= hoje de Brasília` (só dia fechado).
- `climate.series.ready` traz `dias` (1 a 400, em ordem) com `tmax_c`, `tmin_c`, `chuva_mm`, `rs_mj_m2`, `et0_mm` (Hargreaves, a mesma fórmula da Lambda) e `origem`.
- `climate.series.failed` traz `motivo` (`parametros_invalidos` | `clima_indisponivel`) e `datas_ausentes` (só em `clima_indisponivel`).
- As respostas saem em `explant.events` com chave = `type`, herdando `correlation_id` e com `causation_id` = `message_id` do comando.
- Payload fora do contrato vai para a DLQ sem resposta, e falha de infraestrutura passa por retentativa (5 s, 30 s, 5 min) antes da DLQ. Nos dois casos, quem fecha a saga é o prazo.

## Goals / Non-Goals

**Goals:** saga observável e à prova de reentrega; resultado igual ao do código da Lambda; SSE confiável com reconexão; nenhuma simulação fica sem estado final.

**Non-Goals:** desligar ou alterar a Lambda; cancelamento; mudar o front.

## Decisions

### D0. Contratos `simulation.*` v1 em `explant_shared.contratos`
Catálogo é código (kb-messaging): os quatro tipos entram em `contratos.py` antes de qualquer produtor ou consumidor. Todos com `extra="forbid"`.

| `type` | Exchange / fila | Payload |
|---|---|---|
| `simulation.run` | `explant.commands` → `simulation.commands` | `simulacao_id` (UUID), `regiao` (int), `dt_i`, `dt_f` (date), `daily` (bool), `agua` (str normalizado: `"FC"`, `"WP"`, `"SAT"` ou o número em texto), `crop` (str) |
| `simulation.status_changed` | `explant.events` | `simulacao_id`, `status` (`recebida` \| `clima_solicitado` \| `simulando`), `seq` (int ≥ 1) |
| `simulation.completed` | `explant.events` | `simulacao_id`, `seq`, `resultado` (`crescimento`, `solo`, mesmo formato da resposta 200 da Lambda) |
| `simulation.failed` | `explant.events` | `simulacao_id`, `seq`, `motivo` (`parametros_invalidos` \| `clima_indisponivel` \| `tempo_esgotado` \| `erro_interno`), `error` (texto fixo por motivo), `datas_ausentes` (lista de datas, ≤ 400, só em `clima_indisponivel`) |

`seq` é o número da transição, atribuído pela saga: 1 `recebida`, 2 `clima_solicitado`, 3 `simulando`, e o final leva o próximo número. Projeção e SSE ordenam por `seq`, nunca pela ordem de chegada. O instante de cada transição é o `occurred_at` do envelope.

### D1. Reuso do modelo sem tocar na Lambda
A lógica do AquaCrop é extraída para `services/explant-simulation-worker/explant_simulation/modelo.py`, recebendo a tabela climática pronta em vez de buscar a NASA. O mapeamento é `tmin_c→MinTemp`, `tmax_c→MaxTemp`, `chuva_mm→Precipitation`, `et0_mm→ReferenceET`, `data→Date`. A Lambda fica intacta. O `regions.json` é copiado na imagem a partir de `proj-lambda/` (contexto de build na raiz). As versões são fixadas iguais às da Lambda: `aquacrop==3.0.11`, `numpy==1.23.5` e `pandas>=2.0.0`.
- A equivalência é verificada **localmente**, sem AWS: a mesma tabela climática passa por `modelo.py` e por `proj-lambda` `simular_crescimento`, com `buscar_dados_nasa_power` substituído no teste. Não há função implantada para comparar.
- Defeito herdado e mantido: período sem a data de plantio da cultura (ex.: Wheat/Potato curtos) quebra no AquaCrop e vira `erro_interno`, como o 500 da Lambda.
- Alternativa descartada: importar `proj-lambda` como pacote, que acopla os dois deploys.
- Alternativa descartada: mover o código e fazer a Lambda importar, o que mexe num componente em produção fora do escopo.

### D2. Saga orquestrada
Tabela `simulacao.saga (id, status, seq, parametros jsonb, correlation_id, comando_clima_id, prazo, criado_em, atualizado_em, resultado jsonb, erro jsonb)`. Cada transição é gravada numa transação junto com a outbox (`simulacao.outbox`, relay próprio no worker).

| De | Gatilho | Para | Publica |
|---|---|---|---|
| — | `simulation.run` | `recebida` → `clima_solicitado` | `status_changed` ×2, `climate.series.build` |
| — | `simulation.run` com prazo já vencido | `falhou` (`tempo_esgotado`) | `failed` (sem pedir clima) |
| `clima_solicitado` | `climate.series.ready` | `simulando` → `concluida` | `status_changed`, `completed` (D3) |
| `clima_solicitado` | `climate.series.failed` | `falhou` (motivo do clima) | `failed` |
| qualquer não final | prazo vencido | `falhou` (`tempo_esgotado`) | `failed` |

- **Prazo:** `prazo = occurred_at do simulation.run + SIMULATION_SAGA_TIMEOUT_S`. Conta a partir do pedido no gateway, não do consumo, para que pedidos parados na fila (worker fora do ar) também vençam. O vencimento é checado por varredura a cada 5 s (`SELECT ... WHERE prazo < now() AND status NOT IN finais FOR UPDATE SKIP LOCKED`). O timeout de 180 s é menor que a cadeia de retentativa do clima (~5,6 min): resposta depois disso é tardia e ignorada.
- **Correlação da resposta do clima:** pelo `causation_id` da resposta igual a `comando_clima_id` (o `message_id` do `climate.series.build` gravado na saga). O `correlation_id` não serve de chave, porque vem do cabeçalho `X-Correlation-Id` do cliente e pode se repetir. Resposta sem saga correspondente é confirmada com log `clima_sem_saga`.
- **Mapeamento de falhas do clima:** `parametros_invalidos` → `parametros_invalidos` (só por defesa, já que o gateway valida o período, D4) e `clima_indisponivel` → `clima_indisponivel` com `datas_ausentes`.
- **Período pedido ao clima:** `inicio = dt_i` e `fim = dt_f` (inclusivos, como na Lambda), com latitude e longitude da região no `regions.json`.
- **Pedido vencido na fila:** a saga é gravada direto como `falhou` (`tempo_esgotado`) com `seq` 2, publicando `status_changed` `recebida` (seq 1) e `failed` (seq 2), sem pedir clima. Assim o SSE, que já mandou o `recebida` sintético com id 1, não descarta o desfecho.
- **Estado final:** mensagem para saga em estado final é confirmada e ignorada (cenário "Resposta tardia").
- **Idempotência:** `simulation.run` usa a inbox (`simulacao.inbox`), com `simulacao_id` como chave primária da saga (`INSERT ... ON CONFLICT DO NOTHING`): reentrega não cria segunda saga.
- **Filas do worker:** `simulation.commands` (liga `simulation.run`) e `simulation.events` (liga `climate.series.ready` e `climate.series.failed`).

### D3. Execução do modelo e concorrência
O AquaCrop é CPU-bound e síncrono, então roda num `ProcessPoolExecutor` com `SIMULATION_CONCORRENCIA` processos. O handler de `climate.series.ready` faz três passos:
1. Em transação curta própria (sessão separada, commit imediato): `UPDATE saga SET status='simulando' WHERE comando_clima_id=:c AND status='clima_solicitado'` + outbox `status_changed` (seq 3). Se nenhuma linha mudar e a saga estiver em `simulando` (reentrega depois de uma queda do worker), segue sem republicar. Se a saga estiver final ou não existir, confirma e sai.
2. Roda o modelo no pool, fora de qualquer lock da saga.
3. Na transação do consumidor (a mesma da inbox): `UPDATE ... SET status='concluida' WHERE id=:id AND status='simulando'` + outbox `completed`. Se a saga venceu durante a execução, descarta o resultado e loga.

O passo 3 também exige `prazo > agora`. Se o modelo termina depois do prazo e antes da varredura, o resultado é descartado e a varredura fecha como `tempo_esgotado`.
- **Custo aceito:** o modelo roda com a transação do consumidor (inbox) aberta e uma conexão do pool presa por até o prazo. Se o banco cair no meio, o commit falha, a mensagem volta pela retentativa e o modelo roda de novo. O `UPDATE ... WHERE status='simulando'` impede resultado duplicado. Com `SIMULATION_CONCORRENCIA` baixo, o desperdício é tolerável; separar em três transações fica para quando houver medida.
- **Motivo da exceção:** só a exceção própria `ParametroInvalido` de `modelo.py` (região, água, cultura) vira `parametros_invalidos`. Qualquer outra exceção, inclusive `ValueError` interno do pandas ou do numpy, vira `erro_interno`.

Sem o passo 1 separado, `simulando` só seria publicado junto com o `completed` e ficaria invisível. Queda do worker entre os passos 1 e 3 leva a reentrega e nova execução (ao menos uma vez), ou vence pelo prazo.
- **Concorrência:** a fila `simulation.events` usa `prefetch = SIMULATION_CONCORRENCIA`. O `Consumidor` de `explant_shared` ganha um parâmetro opcional de prefetch por assinante (canal próprio). Confirmado no FastStream 0.7.9: `broker.subscriber(..., channel=Channel(prefetch_count=n))` aceita canal por assinante, sem broker nem conexão dedicada; o `Consumidor` recebe `prefetch=None` (padrão) e só cria o canal quando informado. Os outros serviços seguem com o canal padrão (prefetch 10), e os pedidos excedentes esperam no broker.
- **Pool quebrado** (`BrokenProcessPool`, ex.: OOM de um processo): o pool é recriado e a simulação vai para `erro_interno`.
- **Exceção do modelo:** ver "Motivo da exceção" acima. O detalhe vai só para o log (`motivo_falha`, nunca `str(e)` no evento).
- Alternativa descartada: semáforo no handler com o prefetch padrão. Cada mensagem em espera seguraria uma conexão do banco aberta em transação (a inbox é gravada antes do handler).

### D4. Gateway: pedido, estado e SSE
- **Validação (antes de publicar, 400):** as mesmas regras e mensagens do `lambda_handler` atual. São elas: `regiao` obrigatória e no catálogo (`regioes_validas`); `dt_i` e `dt_f` obrigatórios, em texto `YYYY-MM-DD` (`formato`); `dt_f` posterior a `dt_i`; `daily` booleano; `crop` na lista (`culturas_validas`); `agua` no domínio (`formato`). O catálogo é lido do mesmo `regions.json`, copiado na imagem do gateway. Mais três diferenças deliberadas:
  1. `regiao` precisa ser inteiro JSON. Booleano, decimal e texto dão 400 com `regioes_validas`, sem a mensagem crua do Python (corrige a armadilha da kb-api-contract).
  2. Limites do contrato de clima: `dt_i ≥ 1981-01-01`, `dt_f` anterior a hoje no horário de Brasília e período (inclusivo) ≤ 400 dias. Sem eles, o pedido viraria `falhou` assíncrono em vez de 400 imediato.
  3. Corpo malformado ou que não é objeto JSON dá 400 `{"error": "JSON inválido"}`.
- **Pedido:** gera o `id` (UUID) e, na mesma transação, grava `gateway.simulacao_pedido (id, criado_em)` e a outbox (`gateway.outbox`) com `simulation.run`. Responde 202. A tabela é só o recibo do pedido, sem estado: serve para distinguir "aceito e ainda não projetado" de "desconhecido".
- **Leitura de estado** (`GET` e abertura do SSE), em ordem:
  1. Linha em `leitura.simulacao` → devolve a projeção.
  2. Senão, recibo em `gateway.simulacao_pedido` com `criado_em + SIMULATION_SAGA_TIMEOUT_S + 30 s` no futuro → `status` `recebida` (estado sintético, sem `id` de evento no SSE).
  3. Recibo mais velho que isso → `falhou` com `tempo_esgotado`. Cobre o worker fora do ar e um `simulation.run` na DLQ. É coerente com D2, que fecha o pedido vencido do mesmo jeito.
  4. Sem nada disso → 404.
- **SSE:**
  - Cada réplica do gateway declara uma fila exclusiva, `auto_delete` e sem retentativa/DLQ (fora de `declarar_topologia`; eventos de SSE são efêmeros), ligada a `simulation.#` em `explant.events`, e distribui em memória para as conexões abertas daquele `id`.
  - Ao abrir, lê o estado como acima. Se for final, emite e fecha; senão, envia o estado atual e segue com os eventos.
  - **Formato dos eventos** (contrato com o cliente da change 7):
    - `event: status`, `id: <seq>`, `data: {"status": "<recebida|clima_solicitado|simulando>"}`;
    - `event: completed`, `id: <seq>`, `data: <resultado>` (o corpo 200 da Lambda, `{"crescimento": [...], "solo": {...}}`);
    - `event: failed`, `id: <seq>`, `data: {"error": "<texto>", "motivo": "<parametros_invalidos|clima_indisponivel|tempo_esgotado|erro_interno>"}`, com `"datas_ausentes": [...]` só em `clima_indisponivel`.
  - O `recebida` sintético (aceito e ainda não projetado) sai com `id: 1`, o mesmo `seq` que a saga dá a `recebida`. O `failed` sintético sai com o `seq` seguinte ao último enviado.
  - **Id aceito e ainda não projetado:** id que tem recibo em `gateway.simulacao_pedido` responde 200 e espera a projeção (cenário "Eventos antes da projeção"). 404 só para id que o gateway nunca emitiu, decidido antes de abrir o stream.
  - O `id` do evento SSE é o `seq`. Com `Last-Event-ID`, eventos de `seq` menor ou igual não são reenviados, e evento repetido ou atrasado (`seq` ≤ último enviado) é descartado.
  - Comentário de vida a cada 15 s. A conexão fecha no evento final ou, no máximo, em `SIMULATION_SAGA_TIMEOUT_S + 30 s` com o `failed` sintético do passo 3.
- **Simulações em andamento por IP:** o recibo `gateway.simulacao_pedido` ganha `ip_hash` (SHA-256 do `X-Real-IP` com um sal fixo do processo; sem o IP em claro). Antes de aceitar, o gateway conta os recibos do mesmo `ip_hash` ainda dentro de `criado_em + SIMULATION_SAGA_TIMEOUT_S + 30 s` cuja projeção não é final. Se a contagem for ≥ `SIMULATION_MAX_EM_ANDAMENTO_POR_IP` (padrão 3), responde 429 sem publicar nada. Há uma corrida de dois pedidos simultâneos, que podem passar juntos do limite por um; ela é aceita, porque o limite é de custo e não de segurança.
- **Limites do SSE:** a borda aceita no máximo 10 conexões SSE simultâneas por IP (`limit_conn`, 429), e cada réplica do gateway aceita até `SIMULATION_SSE_MAX_CONEXOES` (padrão 200; acima disso, 503). As consultas de estado rodam em transação `READ ONLY` com `statement_timeout` de 2 s. Reconexão cujo `Last-Event-ID` já cobre o evento final fecha sem emitir nada.
- **Rede de segurança:** consulta à leitura a cada 2 s por conexão aberta, para o caso de um evento perdido na fila temporária.

### D5. Projeção
- Tabela `leitura.simulacao (id, status, seq, transicoes jsonb, resultado jsonb, erro jsonb, atualizado_em)`, alimentada pelo projector, que liga `simulation.#` na fila `projector.events` (migração `0005`).
- Upsert por `id`: `transicoes` acumula `{seq, status, instante}` sem duplicar `seq`. `status`, `resultado` e `erro` só mudam se o `seq` recebido for maior que o atual, e um estado final nunca regride (cenário "Transição fora de ordem").
- Tabela lida por outro serviço: `leitura.simulacao` é lida pelo gateway (papel `explant_gateway`, pelos default privileges de `leitura`).

### D6. Retenção
Saga, projeção e recibo ficam 7 dias, apagados pelo job diário de cada serviço (`limpeza.py` no worker; o padrão de `limpar_pings` no projector; o gateway ganha um job equivalente para `simulacao_pedido`). Sem autenticação, o crescimento só é limitado pelo `limit_req` do nginx.

### D7. Sistema de agentes
O mapa ganha a linha `simulation-saga` → `kb-aquacrop`, `kb-messaging`, `kb-services`, e o `config.yaml` ganha a capability, ambos **antes do apply** (tarefa 0.1, exigência do gate). A `kb-aquacrop` passa a citar os dois lugares do modelo (Lambda e worker) na retro.

## Risks / Trade-offs

| Risco | Mitigação | Dono |
|---|---|---|
| Divergência futura entre o modelo da Lambda e o do worker | Teste de equivalência local (D1) nos dois códigos; a change que desligar a Lambda elimina a duplicação | 1.2 |
| Fila temporária do gateway perde eventos num reinício | Leitura da projeção ao conectar e consulta a cada 2 s | 2.3 |
| AquaCrop pesado bloqueia o loop assíncrono | Pool de processos (D3) | 1.4 |
| Imagem grande, com AquaCrop e numpy | Imagem separada só para o worker de simulação | 1.1 |
| Resposta do clima ligada à saga errada (`correlation_id` vem do cliente) | Correlação por `causation_id` = `comando_clima_id` (D2) | 1.3 |
| Simulação sem estado final (worker fora do ar, `simulation.run` ou `climate.series.build` na DLQ) | Prazo a partir do pedido (D2) e `failed` sintético no gateway (D4) | 1.3, 2.2, 2.3 |
| `simulando` invisível ou modelo rodando sob lock da saga | Transição em transação própria antes do modelo (D3) | 1.3, 1.4 |
| Pool de processos quebrado deixa o worker sem executar | Recriação do pool + `erro_interno` (D3) | 1.4 |
| Mudança no `Consumidor` compartilhado afeta todos os serviços | Parâmetro opcional com padrão igual ao atual; suíte da biblioteca roda sem alteração | 0.2 |
| Conexões SSE abertas sem fim e consulta de 2 s por conexão | Fechamento no evento final ou no prazo + 30 s (D4); `limit_req` do nginx | 2.3 |
| Crescimento sem limite das tabelas | Retenção de 7 dias (D6) | 1.3, 2.1, 2.2 |

**Plano de testes por risco:**
- **P0:**
  - reentrega de `simulation.run` sem modelo duplo;
  - timeout (inclusive pedido vencido na fila) e resposta tardia;
  - correlação pelo `causation_id`;
  - equivalência com o código da Lambda.
- **P1:**
  - SSE fim a fim, já terminada, reconexão e pedido sem resposta;
  - falhas com motivo;
  - concorrência máxima;
  - validação de período no gateway.
- **P2:**
  - 202 em menos de 200 ms;
  - retenção.

## Migration Plan

- **Antes do apply:** linha `simulation-saga` no mapa do `CLAUDE.md` e no `config.yaml` (0.1).
- **Ordem:** contratos e `Consumidor` (bloco A) antes de tudo; worker, projector e gateway em paralelo; verificação integrada no fim.
- **Ativação:** tirar `explant-simulation-worker` do profile `pendente`. A rota nova não substitui nada: o front continua na Lambda até a change 7.
- **Rollback:** reverter o commit, o que remove as rotas do gateway e os tipos do catálogo, e voltar o worker ao profile. Só tirar o worker não basta: os pedidos ficariam na fila sem ninguém para consumi-los (o gateway os mostraria como `tempo_esgotado` depois do prazo).
- **Dependência de `harden-simulation-api-validation`:** o código dela já está em `proj-lambda/` e é a fonte que esta change copia (modelo) e replica (validação). Falta só a verificação na nuvem, bloqueada por não haver AWS. O apply pode seguir agora. Como o requisito de validação do gateway lista as regras explicitamente, esta change também pode ser arquivada antes dela.
