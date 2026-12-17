# api-gateway Specification

## Purpose

Define o gateway como único serviço HTTP de negócio do Explant assíncrono: ele recebe pedidos, publica comandos, lê projeções e responde com formato de erro previsível.

## Requirements

### Requirement: Saúde do gateway
`GET /api/health` SHALL responder 200 com `{"status": "ok", "dependencias": {"broker": "ok", "database": "ok"}}`. Se uma dependência estiver fora, responde 503 e marca a dependência como `"indisponivel"`.

#### Scenario: Tudo saudável
- **WHEN** broker e banco estão no ar
- **THEN** a resposta é 200 com as duas dependências `"ok"`

#### Scenario: Broker fora
- **WHEN** o broker está parado
- **THEN** a resposta é 503 com `"broker": "indisponivel"`

### Requirement: Verificação ponta a ponta
`POST /api/health/pipeline` SHALL publicar um `pipeline.ping` e aguardar até 10 s pela projeção. Com sucesso, responde 200 com `{"status": "ok", "atraso_ms": <n>}`; sem confirmação, 504 com `{"error": "Projeção não confirmou em 10 s"}`.

#### Scenario: Caminho íntegro
- **WHEN** todos os serviços estão saudáveis
- **THEN** a resposta é 200 com `atraso_ms` abaixo de 5000

#### Scenario: Projeção parada
- **WHEN** o serviço de projeção está parado
- **THEN** a resposta é 504 com o erro de projeção não confirmada

#### Scenario: Abuso do ping
- **WHEN** um cliente envia `POST /api/health/pipeline` acima de `EXPLANT_RATE_LIMIT_POR_MIN` (com rajada de 20)
- **THEN** as requisições excedentes recebem 429 da borda sem chegar ao gateway, e nenhuma linha nova é gravada na outbox por elas

### Requirement: Formato de erro do gateway
Toda resposta de erro do gateway SHALL ser JSON `{"error": <mensagem>}` em pt-BR, sem stack trace, SQL ou nomes internos.

#### Scenario: Rota inexistente
- **WHEN** o cliente chama `GET /api/nao-existe`
- **THEN** a resposta é 404 com `{"error": "Rota não encontrada"}`

#### Scenario: Falha inesperada
- **WHEN** ocorre uma exceção não tratada no gateway
- **THEN** a resposta é 500 com `{"error": "Erro interno do servidor"}` e o detalhe fica só no log

### Requirement: Pedido assíncrono de simulação
`POST /api/simulations` SHALL aceitar os campos e padrões da simulation-api (`regiao`, `dt_i`, `dt_f`, `daily` padrão `true`, `agua` padrão `"FC"`, `crop` padrão `"Maize"`). Pedido válido SHALL publicar `simulation.run` e responder 202 com `{"id", "status": "recebida", "eventos": "/api/simulations/<id>/events"}`.

#### Scenario: Pedido aceito
- **WHEN** o cliente envia `{"regiao": 60, "dt_i": "2024-10-15", "dt_f": "2025-03-15"}`
- **THEN** a resposta é 202 com `id` e `status` "recebida", em menos de 200 ms

### Requirement: Validação do pedido de simulação
Antes de publicar qualquer mensagem, o gateway SHALL responder 400 com as mesmas mensagens e chaves da simulation-api para:
- `regiao` ausente ou fora do catálogo (`regioes_validas`);
- datas ausentes ou fora de `YYYY-MM-DD`;
- `dt_f` não posterior a `dt_i`;
- `daily` não booleano;
- `crop` fora da lista (`culturas_validas`);
- `agua` fora do domínio (`formato`).

Também SHALL responder 400 quando `regiao` não for inteiro JSON ou o corpo não for objeto JSON.

#### Scenario: Região fora do catálogo
- **WHEN** `regiao` é 99
- **THEN** a resposta é 400 com `error` contendo "Região 99 não existe" e `regioes_validas`, e nada é publicado

#### Scenario: Região que não é inteiro
- **WHEN** `regiao` é `true` ou `"60"`
- **THEN** a resposta é 400 com `regioes_validas` e nada é publicado

### Requirement: Período dentro da série climática
O gateway SHALL responder 400, sem publicar, quando `dt_i` for anterior a 1981-01-01, quando `dt_f` for igual ou posterior ao dia corrente de Brasília (UTC-3) ou quando o período, contando as duas datas, passar de 400 dias.

#### Scenario: Fim do período não fechado
- **WHEN** `dt_f` é a data de hoje em Brasília
- **THEN** a resposta é 400 com `error` indicando que `dt_f` deve ser anterior a hoje, e nada é publicado

#### Scenario: Período longo demais
- **WHEN** o período de `dt_i` a `dt_f` tem 401 dias
- **THEN** a resposta é 400 com `error` indicando o limite de 400 dias, e nada é publicado

### Requirement: Estado da simulação
`GET /api/simulations/{id}` SHALL responder 200 com `status`, os instantes de cada transição e, quando terminada, `resultado` (corpo de sucesso da simulation-api) ou `erro` (`{"error", "motivo"}`, com `datas_ausentes` só no motivo `clima_indisponivel`).

#### Scenario: Simulação concluída
- **WHEN** o cliente consulta uma simulação concluída
- **THEN** a resposta traz `status` "concluida" e `resultado` com `crescimento` e `solo`

### Requirement: Simulação aceita e ainda não projetada
Um id emitido pelo gateway e ainda sem projeção SHALL aparecer como `recebida` até `SIMULATION_SAGA_TIMEOUT_S` + 30 s depois do pedido, e depois disso como `falhou` com motivo `"tempo_esgotado"`. Um id que o gateway nunca emitiu SHALL receber 404 com `{"error": "Simulação não encontrada"}`.

#### Scenario: Consulta logo após o 202
- **WHEN** o cliente consulta o id recebido no 202 antes de a projeção existir
- **THEN** a resposta é 200 com `status` "recebida"

#### Scenario: Pedido sem resposta do serviço de simulação
- **WHEN** o serviço de simulação está parado e passam `SIMULATION_SAGA_TIMEOUT_S` + 30 s desde o pedido
- **THEN** a consulta responde `status` "falhou" com `erro.motivo` "tempo_esgotado"

#### Scenario: Simulação desconhecida
- **WHEN** o cliente consulta um id que o gateway nunca emitiu
- **THEN** a resposta é 404 com `{"error": "Simulação não encontrada"}`

### Requirement: Acompanhamento por SSE
`GET /api/simulations/{id}/events` SHALL responder `text/event-stream` com os eventos de cada transição, um comentário de vida a cada 15 s, e fechar a conexão após o evento final. Id emitido pelo gateway e ainda sem projeção SHALL receber 200 e esperar a projeção; só id que o gateway nunca emitiu recebe 404.

#### Scenario: Acompanhar até o fim
- **WHEN** o cliente abre o SSE logo após o 202
- **THEN** recebe os eventos `status` de cada transição, com `id` crescente, e um `completed`, e a conexão fecha

#### Scenario: Eventos antes da projeção
- **WHEN** o cliente abre o SSE de um id recebido no 202 antes de a projeção existir
- **THEN** a resposta é 200 com `event: status`, `id: 1` e `data: {"status": "recebida"}`, e os eventos seguintes chegam na mesma conexão

#### Scenario: Simulação já terminada
- **WHEN** o cliente abre o SSE de uma simulação já concluída
- **THEN** recebe o evento final imediatamente e a conexão fecha

#### Scenario: SSE de simulação desconhecida
- **WHEN** o cliente abre o SSE de um id que o gateway nunca emitiu
- **THEN** a resposta é 404 com `{"error": "Simulação não encontrada"}`, sem abrir o stream

### Requirement: Formato dos eventos SSE
Os eventos SHALL ter um destes formatos:
- `event: status` com `data: {"status": "<recebida|clima_solicitado|simulando>"}`;
- `event: completed` com `data` igual ao resultado (`{"crescimento", "solo"}`);
- `event: failed` com `data: {"error", "motivo"}` (`datas_ausentes` só em `clima_indisponivel`).

Cada evento SHALL ter `id:` igual ao número da transição: 1 `recebida`, 2 `clima_solicitado`, 3 `simulando`, e o seguinte para o final.

#### Scenario: Formato dos eventos
- **WHEN** a simulação passa para `clima_solicitado`
- **THEN** o cliente recebe `event: status`, `id: 2` e `data: {"status": "clima_solicitado"}`

#### Scenario: Reconexão
- **WHEN** a conexão cai e o navegador reconecta enviando `Last-Event-ID`
- **THEN** só os eventos posteriores àquele id são enviados, sem repetir os anteriores

### Requirement: Simulações em andamento por IP
O gateway SHALL aceitar no máximo `SIMULATION_MAX_EM_ANDAMENTO_POR_IP` (padrão 3) simulações não finais por IP de origem. Acima disso, o `POST` responde 429 `{"error": "Muitas simulações em andamento"}` sem publicar nada. O IP é guardado só como hash no recibo do pedido.

#### Scenario: Simulações demais em andamento
- **WHEN** um IP com 3 simulações ainda não finais envia um novo pedido válido
- **THEN** a resposta é 429 com `"Muitas simulações em andamento"` e nenhum `simulation.run` é publicado

#### Scenario: Vaga liberada
- **WHEN** uma das 3 simulações desse IP termina (ou vence o prazo) e ele envia um novo pedido
- **THEN** a resposta é 202

### Requirement: Teto de conexões SSE
O gateway SHALL aceitar no máximo `SIMULATION_SSE_MAX_CONEXOES` (padrão 200) conexões SSE de simulação abertas por réplica, respondendo 503 acima disso. A borda SHALL aceitar no máximo 10 conexões SSE simultâneas por IP, respondendo 429 acima disso.

#### Scenario: Conexões SSE demais
- **WHEN** a réplica já tem `SIMULATION_SSE_MAX_CONEXOES` conexões SSE abertas e chega mais uma
- **THEN** a resposta é 503 JSON e nenhuma assinatura fica registrada
