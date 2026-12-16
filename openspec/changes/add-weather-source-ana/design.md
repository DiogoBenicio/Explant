# Design

## Context

Ver proposal.md — Why. Usa o núcleo de `add-weather-ingestion-alerta-rio` estendido por `extend-weather-core-sources`:
- protocolo `Fonte`, com `construir(ctx)`;
- `ctx.cursor`, persistido em `clima.fonte_estado.cursor`;
- `ctx.prazo`, vindo de `ANA_ORCAMENTO_S`;
- `ctx.degradado`;
- `ANA_JANELA_HORAS`;
- `coletar_por_item`;
- `Definicao.max_bytes`.

A referência é `AnaAdapter.js` da stratolit.

## Goals / Non-Goals

**Goals:** cobrir todo o catálogo telemétrico em ciclos sem exceder 1 req/s, tocando só `app/fontes/ana.py`, os testes e fixtures e o bloco `# --- ANA` do compose.

**Non-Goals:** HidroWebService REST (preparado só nas variáveis); mudanças no núcleo.

## Decisions

### 1. Serviço SOAP/HTTP-GET legado
- Endpoint: `https://telemetriaws1.ana.gov.br/ServiceANA.asmx`.
- Catálogo: `ListaEstacoesTelemetricas?statusEstacoes=0&origem=0`.
- Dados: `DadosHidrometeorologicos?codEstacao=&dataInicio=&dataFim=` (datas dd/MM/yyyy).
- XML lido com `defusedxml`.
- Hora local da origem convertida para UTC no adaptador; a hora canônica sai do núcleo (`floor(t − 1 s)`).
- Alternativa: HidroWebService REST, mais moderno, mas exige cadastro. Fica como plano B se o legado for desligado.

### 2. Cursor e orçamento
- **Cursor:** `ctx.cursor = {"indice": n, ...}`, índice no catálogo ordenado por código. O adaptador avança o índice a cada estação concluída, com dado ou com erro.
- **Coleta:** feita por `coletar_por_item`, sob `ctx.prazo`, que é `ANA_ORCAMENTO_S` − 60 s de reserva para a gravação. Uma estação com erro da origem é pulada e marca `degradada`, sem travar o cursor.
- **Ritmo:** com 1 req/s, são cerca de 450 estações por execução, e o ciclo completo leva algumas horas.
- **Janela:** ampliada só para a ANA, com `janela_horas_padrao=24` na `Definicao` (e `orcamento_padrao_s=540`), sobrescritos por `ANA_JANELA_HORAS`/`ANA_ORCAMENTO_S`, lida pelo núcleo; os 6 h gerais de `WEATHER_JANELA_HORAS` não mudam.

### 3. Pular estação parada
- `ctx.cursor["vazio_desde"][codigo]` marca a primeira leitura sem dado.
- Passados 15 dias, a estação é pulada por 24 h; `ctx.cursor["pular_ate"][codigo]` guarda até quando.

### 4. Catálogo de reserva
- O último catálogo bem-sucedido fica em `ctx.cursor["catalogo"] = {"em": <UTC>, "estacoes": [códigos]}`. Não há coluna `metadados`: tudo vive no jsonb do cursor, sem migração.
- Falhou o catálogo: usa a reserva se ela tiver até 7 dias, e marca `ctx.degradado = "catálogo de reserva de <data>"`. Resposta acima do teto (`CorpoGrande`) e credencial recusada (`ErroAutenticacao`) não são "catálogo fora do ar": propagam e a execução falha, sem cair na reserva. XML quebrado ou fora do formato ainda cai na reserva (manutenção do serviço legado).
- Sem reserva válida: `ErroFonte`.
- O teto de 1 MB do estado do núcleo cabe cerca de 10 mil códigos de 8 dígitos. Se o catálogo real passar disso, a reserva guarda só os códigos ativos.

### 5. Tamanho da resposta
- A tarefa 1.1 mede `ListaEstacoesTelemetricas`.
- Se passar de 5 MB, declara `max_bytes` na `DEFINICAO`, até 50 MB.

## Risks / Trade-offs

- [Serviço legado desligado sem aviso] → saúde `falha` (circuit breaker do núcleo) e log `coleta_falhou`; plano B HidroWeb com as variáveis já reservadas. Dono: operação.
- [Ciclo de várias horas atrasa estações do fim da lista] → janela de 24 h (`ANA_JANELA_HORAS`) e cursor rotativo. Dono: tarefa 1.2.
- [Catálogo acima de 5 MB vira erro em toda execução] → medição e `max_bytes` na tarefa 1.1.
- [Estação que sempre falha trava a varredura] → cursor avança mesmo com erro (núcleo + tarefa 1.2).
- [Chuva da ANA acumulada de forma diferente do esperado (contador em vez de incremento de 15 min)] → portar a regra do `anaTransformer.js` e cobrir com fixture real na tarefa 1.1.
