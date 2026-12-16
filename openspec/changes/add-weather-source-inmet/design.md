# Design

## Context

Ver proposal.md — Why. A stratolit não coleta observações do INMET (só previsão), então não há referência de código. A API de estações do INMET é conhecida, mas exige token solicitado ao órgão. O endpoint da parceria INMET/Alerta Rio não foi identificado.

Usa o núcleo de `add-weather-ingestion-alerta-rio` estendido por `extend-weather-core-sources`:
- `coletar_por_item`;
- `<FONTE>_ORCAMENTO_S`;
- `ctx.degradado`;
- registro por módulo.

## Goals / Non-Goals

**Goals:**
- INMET completo.
- Parceria investigada, com o resultado registrado.
- Equivalência sem mudança de contrato de mensagens.

**Non-Goals:**
- Deduplicar nas rotas de consulta.
- Filtro global de segredos no log.
- Mudanças em `explant-shared` ou no projector.

## Decisions

### 1. API de estações
- Catálogo em `https://apitempo.inmet.gov.br/estacoes/T` (automáticas).
- A tarefa 1.1 escolhe, com o token em mãos, entre duas opções:
  - **(a) Endpoint em lote por hora** (`/estacao/dados/{data}/{hora}` ou a variante com token, todas as estações numa chamada). Seriam 6 chamadas por execução numa janela de 6 h. Preferido, se existir.
  - **(b) Uma chamada por estação e por janela** em `https://apitempo.inmet.gov.br/token/estacao/{data_ini}/{data_fim}/{codigo}/{token}` (datas `YYYY-MM-DD`). São cerca de 600 chamadas a 1 req/s, com `coletar_por_item` e `INMET_ORCAMENTO_S=540`. O cursor vem do núcleo, se o ciclo não couber numa execução.
- Critério de decisão: o custo em requisições. O resultado fica em Lacunas de contexto e, se for (b), a variável entra no `.env.example`.

### 2. Hora e unidades
- `HR_MEDICAO` (UTC) é o fim do intervalo. O adaptador entrega o instante, e o núcleo aplica `floor(t − 1 s)`: a medição das 12:00 UTC vira a hora 11:00 UTC. A tarefa 1.1 confirma essa leitura.
- Radiação: kJ/m² ÷ 1000 → MJ/m². Valor negativo (noite) vira 0.
- Ausente: `null` e `9999` (sentinela do núcleo).

### 3. Token na URL
É exigência da API. Não há mudança no núcleo:
- o `ClienteHttp` registra só host, status e duração;
- as mensagens de `ErroFonte` têm só host e status;
- o cache por URL fica só em memória.

O teste confere a ausência do token em caplog, outbox e `coleta_execucao.erro`. Alternativa descartada: filtro no logger de `explant-shared`. Ele afeta todos os serviços e é redundante.

### 4. Parceria como investigação com prazo (tarefa 1.1)
- Procurar o endpoint no portal e no mapa do INMET (camadas de estações parceiras).
- Se não houver acesso estável e público ou autorizado, a fonte fica desabilitada e a lacuna é registrada.
- `DEFINICAO` da `inmet-alertario` com `credenciais=("INMET_ALERTARIO_URL",)`: com URL vazia e `ENABLED=true`, a fonte fica `sem_credencial`, sem requisições. Isso evita que o padrão `ENABLED=true` do registro ligue uma fonte sem endpoint.

### 5. Equivalência
- Calculada em `persistencia.gravar_coleta`, ao inserir uma estação **nova**, porque o adaptador não acessa o banco:
  1. pré-filtro por bbox de cerca de 0,005° em `clima.estacao` de **outras** fontes;
  2. distância haversine ≤ 200 m;
  3. nome normalizado igual.
- Normalização do nome: sem acentos, minúsculas, sem pontuação e sem os prefixos `estação`, `est`, `pcd` e `posto`.
- A estação nova aponta para a estação já existente (`metadados.equivalente_a = "<fonte>:<código>"`). Nunca encadeia: se a existente já aponta para outra, a nova aponta para o destino final. Com dois candidatos, vence o mais próximo.
- Não há campo novo no contrato: `metadados` já é livre e o projector o grava.
- Uma equivalência criada é registrada no log `estacao_equivalente`, para revisão.
- Fica disponível para qualquer par de fontes. SIBH e FUNCEME não a reimplementam: ganham ao serem mergeadas depois.

## Risks / Trade-offs

- [Token negado ou demorado] → fonte em `sem_credencial`; nada mais é bloqueado.
- [URL ou formato da API diferente do esperado] → a tarefa 1.1 confirma antes do adaptador.
- [600 chamadas por execução estourando o tempo] → endpoint em lote (1.1) ou `INMET_ORCAMENTO_S` com cursor.
- [Falso positivo de equivalência] → exige distância e nome; log `estacao_equivalente`.
- [Estação existente descoberta depois da nova fica sem vínculo] → aceito. A equivalência só é calculada na descoberta, e a dedupe nas consultas é de uma change futura.
