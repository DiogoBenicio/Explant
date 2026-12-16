# Design

## Context

Ver proposal.md — Why. Usa o núcleo de `add-weather-ingestion-alerta-rio` estendido por `extend-weather-core-sources`:
- `ctx.enviar` (POST);
- `ctx.obter(url, headers=)`;
- `ctx.memoria`, que vive o processo inteiro e nunca vai ao banco.

O adaptador é reconstruído a cada execução, então o token não pode ficar na instância.

A referência é `CemadenAdapter.js` da stratolit: token no SGAA, dados na PED, rede 11 = pluviômetros.

## Goals / Non-Goals

**Goals:** renovação de token sem tempestade de pedidos e sem vazar segredo, tocando só `app/fontes/cemaden.py`, os testes e fixtures e o bloco `# --- CEMADEN` do compose.

**Non-Goals:** outras redes do CEMADEN; mudanças no núcleo ou em `explant-shared`.

## Decisions

### 1. Token
- Obtido com `ctx.enviar("https://sgaa.cemaden.gov.br/SGAA/rest/controle-token/tokens", json={email, password})`.
- Token e expiração ficam em `ctx.memoria["token"]`: só em memória, por fonte, durante a vida do processo. Num reinício, o worker pede um novo.
- Não guarda token vazio nem com menos de 120 s de validade.
- Alternativa descartada: guardar no banco. Espalha segredo e não vale a pena pelo custo de um pedido no reinício.

### 2. Exclusão mútua
`asyncio.Lock` guardado em `ctx.memoria["lock"]`, em volta da obtenção do token.

### 3. Dados
- `ctx.obter("https://sws.cemaden.gov.br/PED/rest/pcds/pcds-dados-recentes?rede=11&uf=<UF>", headers={"token": ...})`, uma chamada por UF.
- Com cabeçalho não há cache, então a repetição depois da renovação faz nova requisição.
- `CEMADEN_RATE_POR_S` padrão 5.
- Sensores lidos (`id_sensor`): 10 = chuva (mm acumulados nos 10 min que terminam em `datahora`), 60 = temperatura (°C) e 90 = umidade (%). O núcleo soma a chuva e tira a média dos demais por hora. Outros sensores (ex.: 240, intensidade) são ignorados.
- `id_sensor` é lido como int ou texto de dígitos ASCII; outro tipo é descartado. Descartes (registro que não é objeto, `id_sensor`, `datahora`, `codestacao` ilegíveis ou valor ilegível) são contados e saem num único log por execução (`cemaden_registros_descartados`), sem conteúdo da resposta.
- UF que devolve registros mas nenhum com estação, hora e `id_sensor` legíveis é contrato quebrado (`ContratoQuebrado`). Sensor fora de `SENSORES` ou valor ausente não conta como quebra.
- Rodízio: `ctx.cursor["ultima"]` = última UF tentada (com sucesso ou erro da origem, incluindo contrato quebrado da UF; não avança em erro de autenticação nem no item cortado pelo prazo). A execução começa na UF seguinte na ordem de `CEMADEN_UFS`; cursor ausente ou inválido recomeça do início.
- Cada UF é um item de `coletar_por_item`: uma UF com erro da origem marca `degradada` e as outras seguem.

### 4. Renovação em 401/403
- O `ErroAutenticacao` da chamada de dados é capturado **uma vez por execução**.
- O adaptador apaga o token da memória, renova e repete a chamada.
- Um segundo `ErroAutenticacao` propaga, e a execução termina em `falha`.

### 5. Segredos
Nenhum filtro novo de log.
- O `ClienteHttp` do núcleo registra só host, status e duração.
- `clima.coleta_execucao.erro` recebe só mensagens de `ErroFonte`, com host e status.
- O adaptador nunca põe e-mail, senha ou token em mensagem de erro nem em log.

O teste confere caplog, outbox e `coleta_execucao.erro`. Alternativa descartada: filtro no logger de `explant-shared`. Ele afeta todos os serviços e conflitaria com o INMET.

### 6. Credenciais
`DEFINICAO.credenciais = ("CEMADEN_EMAIL", "CEMADEN_PASSWORD")`. Sem elas, o núcleo publica `sem_credencial` e não faz requisições.

## Risks / Trade-offs

- [PED muda o contrato] → JSON inesperado vira `ContratoQuebrado` → saúde `falha`. Teste com fixture real (tarefa 1.2).
- [Limite real da PED desconhecido] → padrão conservador de 5 req/s; respeito a `Retry-After` (núcleo).
- [Validade do token desconhecida] → margem de 120 s e renovação única em 401/403 (tarefa 1.1).
- [Segredo vazando em mensagem do adaptador] → teste de ausência em caplog, outbox e `coleta_execucao.erro` (tarefa 1.1).
