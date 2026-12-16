# Tasks

> Pré-requisito: `add-weather-ingestion-alerta-rio` arquivada. Esta change é a Fase 0 das fontes: precisa estar aplicada e mergeada em `develop` antes de abrir os worktrees das `add-weather-source-*`.

> **Ordem de implementação (dono de arquivo).** 1.1–1.5 tocam `registro.py`, `fontes/base.py` e `agendador.py`; por isso vão em ondas:
> - **Onda 1 (paralela):** (A) 1.1 e depois 1.2, um só agente: `registro.py`, `fontes/base.py` (`Definicao` com `max_bytes`, `Contexto` com `obter`/`enviar`/`prazo`), `fontes/alertario.py`, `agendador.py`, `tests/test_agendador*.py`. (B) parte HTTP de 1.3 e 1.5: só `app/http.py` (`post`, `max_bytes` no construtor) e `tests/test_http.py`. (C) 1.7: só `docker-compose.yml`.
> - **Onda 2 (paralela, depois da 1):** (D) 1.6: só `coletar_por_item` em `fontes/base.py` e `tests/test_base*.py`. (E) fiação de 1.3, 1.4 e 1.5: só `agendador.py` (`ctx.obter` com cabeçalhos, `ctx.enviar`, janela, `ctx.prazo`, fábrica do cliente com `max_bytes`), `registro.py` (`ConfigFonte` com `janela_horas`, `orcamento_s`, `max_bytes`, campos com padrão) e `tests/test_agendador*.py`.
> - **Onda 3:** 2.1 (só depois de terminar a medição em andamento no compose; não subir nem derrubar o compose antes) com 2.2 em paralelo; por último 3.1.

## 1. Núcleo

- [x] 1.1 [backend] Registro por descoberta (P1): `Definicao` movida para `fontes/base.py` (com `max_bytes`, padrão 5 MB) e reexportada por `registro.py`, `DEFINICAO` por módulo em `app/fontes/`, varredura com `pkgutil` sobre o pacote recebido como parâmetro (padrão `app.fontes`), id repetido e import com erro falham na partida, `URL_ALERTARIO` reexportado; testes do registro e `tests/test_agendador.py` selecionando por id, sem `[0]` nem desestruturação (P6); verificar com os testes dos cenários "Fonte nova sem tocar o núcleo" e "Id repetido"
- [x] 1.2 [backend] Contexto da fonte (P2): `Contexto` em `fontes/base.py`, `construir(ctx)`, cursor lido de `clima.fonte_estado.cursor` e gravado na transação final com sucesso ou erro (teto de 1 MB), `memoria` por fonte no `Agendador`, erro em `gravar_coleta` mantém o cursor anterior, `degradado` publicando `degradada` com o motivo em `coleta_execucao.erro`, zerando o circuit breaker e logando `coleta_degradada`; fontes falsas dos testes passam a `construir(ctx)`; verificar com os testes dos cenários "Cursor preservado após erro", "Falha ao gravar não avança o cursor", "Memória fora do banco", "Estado grande demais", "Execução degradada pela fonte" e "Motivo de falha registrado"
- [x] 1.3 [backend] Cabeçalhos e POST (P3): `ctx.obter(url, headers=)` com cache só sem cabeçalho, `ctx.enviar` com `ClienteHttp.post` sem cache, mesmo limitador e regra de 401/403; verificar com os testes dos cenários "Token por POST" e "POST recusado" (caplog sem cabeçalho nem corpo)
- [x] 1.4 [backend] Janela e orçamento por fonte (P4): `<PREFIXO>_JANELA_HORAS` e `<PREFIXO>_ORCAMENTO_S` em `ConfigFonte`, validação na partida (orçamento de até 60 s falha), `ctx.prazo` em `loop.time()` com reserva de 60 s; verificar com os testes dos cenários "Janela própria da fonte", "Janela inválida", "Orçamento esgotado com dados parciais" (tempo real com orçamento de 61 s e transporte lento: o relógio do loop não é injetável), "Orçamento inválido" e "Orçamento menor que a reserva", e com um teste de cancelamento pelo prazo sem conexão vazada
- [x] 1.5 [backend] Teto por fonte (P5): `Definicao.max_bytes` (padrão 5 MB, máximo 50 MB) até o `ClienteHttp`; verificar com os testes dos cenários "Resposta acima do padrão" e "Teto próprio da fonte"
- [x] 1.6 [backend] Erro por item (P8): `coletar_por_item` em `fontes/base.py`, respeitando `ctx.prazo` (item cortado pelo prazo não conta; prazo sozinho não degrada; nenhum item tentado não é erro); verificar com os testes dos cenários "Uma estação com erro", "Todas as estações com erro", "Orçamento esgotado sem falha de item" e "Credencial recusada no meio"
- [x] 1.7 [backend] Compose (P7): trocar o comentário de credenciais do `environment:` do `explant-weather-worker` pelas âncoras `# --- ANA`, `# --- CEMADEN`, `# --- INMET`, `# --- SIBH` e `# --- FUNCEME`, cada uma seguida de linha em branco; verificar com `docker compose config` sem erro

## 2. Verificação e documentação

- [ ] 2.1 [testes] Suíte completa do weather-worker verde (`pytest`, com `TESTE_WEATHER_PG_DSN`) e 1 h de compose com só o Alerta Rio: horas projetadas no `explant-database`, saúde `ok`, `clima.fonte_estado.cursor` igual a `{}` e duração das coletas no log `coleta_ok`; registrar o resultado no fim deste arquivo
- [x] 2.2 [docs] README, seção "Coleta de dados climáticos": variáveis opcionais por fonte `<FONTE>_JANELA_HORAS` e `<FONTE>_ORCAMENTO_S`, e o texto "Hoje só a fonte Alerta Rio está implementada" mantido neutro para as fontes entrarem uma a uma na Fase 2; verificar contra o `.env.example`

## 3. Atualizar micro skills

- [x] 3.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; reestrutura a `kb-weather-sources` para ≤ 40 linhas com o núcleo (contexto, cursor, prazo, erro por item, teto, registro por módulo) e um bloco curto por fonte (hoje só Alerta Rio; as outras entram nos retros da Fase 2); verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
- Fase 0: `ConfigFonte.janela_horas` sem teto superior — resolvido na correção da revisão (janela ≤ 8760 h, orçamento ≤ 86400 s).
- Fase 0: teste de teto por fonte injeta transporte pelo atributo privado `_transport` (a fábrica padrão do `Agendador` não aceita transporte).
- Fase 0 (2.1): na partida com volumes novos, o worker publica a saúde de todas as fontes (inclusive `desabilitada`) antes de o projector declarar a fila; o relay loga `relay_sem_rota` (15 vezes em 2026-12-16 12:14) e reenvia, sem perda (outbox 0 pendentes). Corrida de partida benigna; avaliar `depends_on` do projector ou declarar a fila no publicador.
