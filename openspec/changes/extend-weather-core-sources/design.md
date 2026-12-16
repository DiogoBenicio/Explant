# Design

## Context

O gate das cinco changes `add-weather-source-*` (readiness check) achou divergências entre o que elas assumem e o núcleo real de `add-weather-ingestion-alerta-rio`:
- **Estado:** o `Executor` não lê nem grava `fonte_estado.cursor`, e o adaptador é reconstruído a cada execução.
- **Janela:** a janela é global.
- **Requisições:** o `obter(url)` só faz GET sem cabeçalho.
- **Saúde:** uma execução sem erro publica sempre `ok`.
- **Registro:** o registro é uma tupla única em `registro.py`, e os testes do registro desestruturam uma lista de um elemento.

As cinco serão aplicadas em paralelo, em worktrees, então essas extensões precisam existir antes e ter um dono só.

## Goals / Non-Goals

**Goals:**
- Cada fonte nova toca só `app/fontes/<fonte>.py`, os seus testes e fixtures e o próprio bloco no compose.
- Nenhuma mudança de contrato de mensagens.

**Non-Goals:**
- Adaptadores novos.
- `motivo` na saúde.
- Filtro global de segredos no log.
- Equivalência entre fontes.

## Decisions

### P1. Registro por descoberta
- Cada módulo de `app/fontes/` pode exportar `DEFINICAO` (a `Definicao` atual).
- `carregar_registro` varre `app.fontes` com `pkgutil`, ordena por id e falha na partida se houver id repetido ou módulo com erro de import.
- A definição do Alerta Rio vai para `fontes/alertario.py`; `registro.py` reexporta `URL_ALERTARIO`.
- `Definicao` passa para `fontes/base.py`, já com o campo `max_bytes` (P5). O módulo de fonte importa só `fontes/base.py`, nunca `registro.py`: sem import circular. `registro.py` reexporta `Definicao`.
- `carregar_registro(env, pacote=app.fontes)`: o pacote varrido é parâmetro, para o teste da fonte nova usar um pacote temporário sem criar arquivo em `app/fontes/`.

Alternativas:
- (a) Âncoras de comentário dentro da tupla: frágil, porque linhas adjacentes ainda conflitam.
- (b) Uma lista explícita em `fontes/__init__.py`: o mesmo conflito, só mudado de lugar.

Decidiu a ausência de arquivo compartilhado entre as fontes. O custo é baixo (cerca de 15 linhas), e é reversível (voltar à tupla).

### P2. Contexto da fonte
- `Definicao.construir(ctx)` recebe um `Contexto` com os campos:
  - `obter`, `enviar` e `env`;
  - `cursor: dict`: cópia de `clima.fonte_estado.cursor`;
  - `memoria: dict`: um por fonte, vive no `Agendador` enquanto durar o processo;
  - `prazo`: instante monotônico ou `None`;
  - `degradado: str | None`.
- **Cursor:**
  - O executor grava `ctx.cursor` na transação final, **com sucesso ou com erro**. O adaptador avança o cursor à medida que conclui cada item, de modo que uma estação que sempre falha não trava a varredura.
  - Erro **na gravação** das leituras (`gravar_coleta`) mantém o cursor anterior: as leituras foram desfeitas, e avançar o cursor as perderia.
  - Erro **na coleta** (autenticação ou contrato no meio da varredura) grava o cursor, e as leituras dos itens já concluídos naquela execução não são gravadas. Elas voltam na próxima passada do cursor, desde que a volta caiba na janela da fonte (ver Risks).
  - Cursor com mais de 1 MB serializado é erro de execução, para conter o crescimento.
- **Degradação:** execução sem exceção e com `ctx.degradado` preenchido publica `degradada`, e o texto vai para `coleta_execucao.erro`. Conta como sucesso para o circuit breaker: zera as falhas consecutivas, atualiza o último sucesso e grava `coleta_execucao.status = 'ok'`. Log `coleta_degradada` com a fonte e o motivo.
- **Compatibilidade:** o protocolo `Fonte` (`estacoes()`, `coletar(janela)`) não muda.

Alternativa descartada: `coletar(janela, cursor) -> (leituras, cursor)`. Ela muda o protocolo de todas as fontes e não resolve a memória entre execuções (token do CEMADEN).

### P3. Cabeçalhos e POST
- `ctx.obter(url, *, headers=None)`: GET. O cache dentro da execução vale só sem cabeçalho, porque um token renovado precisa de nova requisição.
- `ctx.enviar(url, *, json=None, data=None, headers=None)`: POST pelo `ClienteHttp.post`, sem cache.
- Mesmo limitador por host, mesmas retentativas (só 429/5xx/timeout/rede) e mesma regra de 401/403 (vira `ErroAutenticacao`).
- O log continua só com host, status e duração.

### P4. Janela e orçamento por fonte
- `ConfigFonte.janela_horas` vem de `<PREFIXO>_JANELA_HORAS`; vazio usa `Definicao.janela_horas_padrao` (opcional) e, sem ele, `WEATHER_JANELA_HORAS`.
- `ConfigFonte.orcamento_s` vem de `<PREFIXO>_ORCAMENTO_S`; vazio usa `Definicao.orcamento_padrao_s` (opcional); sem nenhum dos dois, sem prazo. Assim a fonte já nasce com o orçamento e a janela que o seu ciclo exige (ANA 540 s e 24 h; INMET e FUNCEME 540 s) sem depender do `.env`; a variável de ambiente só sobrescreve.
- Os padrões da `Definicao` passam pelas mesmas regras e tetos da variável, na partida (`ValueError` nomeando fonte e campo).
- 0, negativo ou não numérico falha na partida, como os demais limites. Orçamento de até 60 s também falha: o prazo nasceria vencido e a fonte nunca coletaria.
- Tetos: `<PREFIXO>_JANELA_HORAS` ≤ 8760 e `<PREFIXO>_ORCAMENTO_S` ≤ 86400; acima falha na partida, nomeando só a variável (valor absurdo viraria janela de séculos ou prazo que nunca vence).
- O executor usa a janela da fonte no `Janela` e no filtro.
- `ctx.prazo = início + orçamento − 60 s`, na base de `loop.time()` (a do `asyncio.timeout_at`). A reserva de 60 s cobre a gravação, de modo que a execução inteira termina perto do orçamento.
- O relógio do loop não é injetável (mesma restrição do `aiolimiter`): o teste usa tempo real com orçamento de 61 s (prazo de 1 s) e transporte lento.
- O adaptador põe cada requisição sob `asyncio.timeout_at(ctx.prazo)`. Ao estourar, para a varredura e devolve o que já leu.

### P5. Teto por fonte
- `Definicao.max_bytes` (padrão `MAX_BYTES` = 5 MB, máximo aceito 50 MB) vai para o `ClienteHttp` da fonte.
- Acima do teto é `CorpoGrande` (subclasse de `ErroFonte`, definida em `app/fontes/base.py` para `coletar_por_item` poder importá-la sem ciclo), sem retentativa. A constante do teto padrão é uma só (`MAX_BYTES_PADRAO` em `base`; `app.http.MAX_BYTES` a reexporta). Em `coletar_por_item`, `CorpoGrande` propaga como autenticação e contrato quebrado: falha a execução, não degrada por item.

### P6. Testes do registro por id
Os testes selecionam com `{c.id: c for c in carregar_registro(env)}["alertario"]`. Assim, fonte nova não quebra nem edita esses testes.

### P7. Âncoras no compose
- O comentário "credenciais de ANA, CEMADEN… voltam aqui" é trocado por cinco âncoras: `# --- ANA`, `# --- CEMADEN`, `# --- INMET`, `# --- SIBH` e `# --- FUNCEME`.
- Cada change insere as próprias variáveis logo abaixo da sua âncora. A âncora seguinte é uma linha inalterada que separa os blocos, então o merge fica limpo.
- Continua a regra de não passar credenciais de fonte não implementada.

### P8. Erro por item
- Helper `coletar_por_item(itens, fn, ctx)` em `fontes/base.py`. A regra de três está satisfeita: ANA, INMET, SIBH e FUNCEME.
- Comportamento:
  - Executa item a item e respeita `ctx.prazo`: não começa item com o prazo vencido e põe cada item sob `asyncio.timeout_at(ctx.prazo)`.
  - O item interrompido pelo prazo não conta como tentado nem como falha. Prazo esgotado, sozinho, não marca degradação: a varredura rotativa (ANA, FUNCEME) para no prazo em toda execução.
  - Engole `ErroFonte` de um item, logando `item_falhou` (fonte e motivo: só host e status), contando as falhas e marcando `ctx.degradado`.
  - Propaga `ErroAutenticacao`, `ContratoQuebrado` e `CorpoGrande`.
  - Levanta `ErroFonte` se todos os itens tentados falharem (com ao menos um tentado). Nenhum item tentado devolve lista vazia, sem erro.
  - `ctx.degradado` = "<n> de <m> itens com falha (último: <texto do último ErroFonte>)"; o `ErroFonte` final, quando todos falham, usa o mesmo texto.
- Alternativa: cada adaptador tratar do seu jeito. Recusada pelo risco de engolir erro de autenticação.

## Risks / Trade-offs

- [A descoberta importa módulo quebrado e derruba a partida] → é intencional (falha cedo). O teste cobre id e prefixo repetidos, `DEFINICAO` de tipo errado e módulo inválido; módulo sem `DEFINICAO` é logado e ignorado.
- [O cursor cresce sem limite (catálogo de reserva da ANA no jsonb)] → teto de 1 MB serializado (P2) e teste.
- [Execução degradada esconde falha persistente de poucas estações] → a contagem de itens com falha vai em `coleta_execucao.erro` e no log `coleta_degradada`.
- [Prazo cancela requisição no meio] → o `ClienteHttp` fecha o stream no `finally`. Teste de cancelamento sem conexão vazada (tarefa 1.4).
- [Erro de autenticação ou contrato no meio da varredura descarta as leituras dos itens já concluídos, com o cursor avançado] → a perda se limita a uma execução e é relida na próxima passada, se o ciclo do cursor couber na janela da fonte. Dono: cada change de fonte com cursor dimensiona `<FONTE>_JANELA_HORAS` ≥ duração do ciclo (ANA: 24 h). O núcleo não avança o cursor quando a gravação falha (tarefa 1.2).
- [Gravação passa da reserva de 60 s e a execução estoura o orçamento] → aceito: com `max_instances=1` e `coalesce`, a execução seguinte só atrasa. A duração fica no log `coleta_ok` e é conferida na tarefa 2.1.
- [Fonte sem a variável `_ENABLED` no compose fica ligada (padrão `true`)] → as âncoras do compose e a nota de dono de arquivo das changes de fonte exigem o bloco completo de variáveis.

## Plano de fases das fontes

- **Fase 0 (serial):** esta change.
- **Fase 1 (paralela, worktrees):** cada `add-weather-source-<fonte>` toca só:
  - `app/fontes/<fonte>.py`;
  - `tests/test_<fonte>*.py` e `tests/fixtures/<fonte>*`;
  - o próprio bloco no compose;
  - a pasta da change.

  O INMET também é dono de `app/persistencia.py`.
- **Fase 2 (serial em `develop`, sessão principal):**
  1. Merges na ordem SIBH → CEMADEN → INMET → ANA → FUNCEME.
  2. Uma verificação integrada única de cerca de 3 h com as cinco fontes.
  3. Para cada change: README, roadmap, retro e archive.
