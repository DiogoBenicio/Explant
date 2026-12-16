# Design

## Context

Ver proposal.md — Why. A referência é `FuncemeAdapter.js` da stratolit:
- base `https://api1.funceme.br/rpc`;
- descoberta em `v3/dado-sensor?sensor=&instituicao=&intervalo=1h&periodo=24h`;
- instituições 1 FUNCEME, 41 INMET, 190 CIIAGRO e 116 INEMA-BA;
- série em `v1/dado-sensor-grafico?estacao=&sensor=&periodo=<N>h`, com `periodo` derivado da janela de coleta (padrão 6 h, como na referência).

Usa o núcleo de `add-weather-ingestion-alerta-rio` estendido por `extend-weather-core-sources`:
- `ctx.cursor`;
- `ctx.prazo`, vindo de `FUNCEME_ORCAMENTO_S` ou do `orcamento_padrao_s=540` da `Definicao` (extend-weather-core-sources P4);
- `ctx.degradado`;
- `coletar_por_item`;
- `<FONTE>_JANELA_HORAS`.

## Goals / Non-Goals

**Goals:** cobertura do Ceará e vizinhos sem duplicar o INMET quando a fonte INMET estiver ativa, tocando só `app/fontes/funceme.py`, os testes e fixtures e o bloco `# --- FUNCEME` do compose.

**Non-Goals:** rede de voluntários (dados diários); mudanças no núcleo.

## Decisions

### 1. Descoberta
- 4 instituições × 4 sensores (temperatura, umidade, pressão e chuva) = 16 chamadas por ciclo, que entram no orçamento.
- `FUNCEME_SKIP_INSTITUICOES` aceita nomes (`FUNCEME`, `INMET`, `CIIAGRO`, `INEMA-BA`, sem caixa). O adaptador traduz para os ids da API (1, 41, 190, 116), e nome desconhecido falha na construção da fonte.
- A instituição de origem vai em `metadados.instituicao` da estação.

### 2. Série
- Uma chamada por estação com os 4 sensores (`sensor=2,6,14,22`) a 1 req/s; a API devolve todos numa resposta, como no `FuncemeAdapter.js` da stratolit. Medido na Fase 1: ~669 estações, ~0,35 s por chamada.
- Cada estação é um item de `coletar_por_item`, sob `ctx.prazo` (orçamento − 60 s; padrão 540 s declarado na `Definicao`, sobrescrito por `FUNCEME_ORCAMENTO_S`). O adaptador não impõe prazo próprio.
- `ctx.cursor["indice"]` avança por estação concluída, mesmo com erro.
- Ciclo medido na 1.2: ~450 estações por execução (480 s menos 20–35 s de descoberta), 2 execuções por ciclo, revisita em até 2 h com cron horário. Cabe nas 6 h de `WEATHER_JANELA_HORAS`, então não há `FUNCEME_JANELA_HORAS`. Com `FUNCEME_SKIP_INSTITUICOES=INMET`, 237 estações cabem numa execução.
- `periodo` da série = `ceil(horas da janela de coleta)` no formato `<N>h` (mínimo 1; 6 h na janela padrão, 24 h se `FUNCEME_JANELA_HORAS=24`), de modo que a série cobre sempre a janela que o núcleo relê. Só `6h` e `24h` foram vistos na API; outros valores seguem o mesmo formato.
- `ctx.cursor["indice"]` não avança com `ContratoQuebrado` nem com a estação cortada pelo prazo.

### 3. Catálogo de reserva
- O último catálogo de descoberta bem-sucedido fica em `ctx.cursor["catalogo"] = {"em", "estacoes": [{"codigo", "instituicao"}]}`: só o necessário para varrer (código numérico ASCII; a instituição permite respeitar `FUNCEME_SKIP_INSTITUICOES`). Reservas antigas com mais campos continuam válidas.
- Limite de `MAX_CODIGOS_RESERVA` (10 000, como na ANA): acima disso guarda os primeiros por código, com log. No pior caso o cursor fica bem abaixo de 1 MB.
- Falhou a descoberta: usa a reserva de até 7 dias com `ctx.degradado` e `estacoes()` vazio (nome e posição já gravados não são sobrescritos, como na ANA). Sem reserva válida: `ErroFonte`.

### 4. Hora
- O instante de cada leitura é convertido para UTC no adaptador (o fuso da origem é confirmado na tarefa 1.1).
- A hora canônica sai do núcleo: a leitura com fim t vai para `floor(t − 1 s)`.

### 5. Duplicata com o INMET
- O padrão é não ignorar nada, porque a fonte INMET exige token que pode não existir.
- Com o INMET ativo, o usuário define `FUNCEME_SKIP_INSTITUICOES=INMET`.
- A equivalência por distância (change INMET, mergeada antes) cobre o resto.

### 6. Contrato
- Modelos pydantic estritos no próprio adaptador; `ValidationError` ou JSON inválido vira `ContratoQuebrado`. A execução termina em erro, sem gravar nada, e o erro fica em `clima.coleta_execucao.erro`.
- Sem helper no núcleo nem dependência da change SIBH.

## Risks / Trade-offs

- [API RPC muda sem aviso] → validação de contrato e saúde `falha`. Dono: tarefa 1.1.
- [Duplicata INMET quando o usuário esquece a variável] → equivalência por distância e nome (change INMET). Orientação no README (Fase 2).
- [Ciclo maior que a janela deixa buracos] → estimativa e `FUNCEME_JANELA_HORAS` na tarefa 1.2.
- [Fuso da origem errado desloca as horas] → fixture real com hora conhecida na tarefa 1.1.
