# simulation-saga Specification

## Purpose

Executa a simulação de safra de forma assíncrona e orquestrada: obtém o clima, roda o modelo de cultura e publica cada mudança de estado até o resultado ou a falha explicada.

## Requirements

### Requirement: Estados da simulação
Cada simulação SHALL passar pelos estados `recebida`, `clima_solicitado` e `simulando`, e terminar em `concluida` ou `falhou`. Publica `simulation.status_changed` a cada transição e `simulation.completed` ou `simulation.failed` no fim. Cada evento SHALL levar o número da transição (`seq`): 1 `recebida`, 2 `clima_solicitado`, 3 `simulando`, e o seguinte para o evento final.

#### Scenario: Caminho feliz
- **WHEN** uma simulação válida é pedida e clima e modelo funcionam
- **THEN** são publicadas as transições `recebida` (seq 1), `clima_solicitado` (seq 2), `simulando` (seq 3) e um `simulation.completed` (seq 4)

#### Scenario: Simulando visível durante o modelo
- **WHEN** o modelo está em execução
- **THEN** o `simulation.status_changed` de `simulando` já foi publicado

### Requirement: Orquestração do clima
Ao receber `simulation.run`, o serviço SHALL resolver a região no catálogo e enviar `climate.series.build` com a latitude e a longitude da região, `inicio` = `dt_i` e `fim` = `dt_f`, mantendo o `correlation_id` do pedido. A resposta do clima SHALL ser associada à simulação pelo `causation_id`, igual ao `message_id` do comando enviado, e nunca pelo `correlation_id`.

#### Scenario: Região resolvida
- **WHEN** chega `simulation.run` da região 60
- **THEN** é enviado `climate.series.build` com as coordenadas da região 60, o período do pedido e o mesmo `correlation_id`

#### Scenario: Correlation id repetido
- **WHEN** duas simulações com o mesmo `correlation_id` estão em `clima_solicitado` e chega o `climate.series.ready` de uma delas
- **THEN** só a simulação cujo comando gerou a resposta avança

### Requirement: Resultado equivalente ao da simulação atual
Com a série climática pronta, o serviço SHALL rodar o modelo com os mesmos parâmetros e semântica da simulation-api (`crop`, `agua`, `daily`) e publicar em `simulation.completed` um resultado com o mesmo formato do corpo de sucesso da simulation-api (`crescimento` e `solo`).

#### Scenario: Equivalência com a Lambda
- **WHEN** a região 60 é simulada de 2024-10-15 a 2025-03-15 com a mesma série climática no serviço e no código da Lambda (`proj-lambda`, executado localmente)
- **THEN** `solo.prod` difere em até 1 % e `crescimento` tem o mesmo número de pontos

### Requirement: Tempo máximo da saga
Uma simulação que não termine em `SIMULATION_SAGA_TIMEOUT_S` segundos (padrão 180), contados do instante do pedido (`occurred_at` do `simulation.run`), SHALL ir para `falhou` com motivo `"tempo_esgotado"`. Mensagens que chegarem depois para ela são ignoradas.

#### Scenario: Clima não responde
- **WHEN** o serviço de clima está parado, ou o comando foi para a fila morta, e passam 180 s
- **THEN** a simulação vai para `falhou` com motivo `"tempo_esgotado"`

#### Scenario: Resposta tardia
- **WHEN** a série chega depois que a simulação já falhou por tempo
- **THEN** a simulação continua em `falhou` e o modelo não é executado

#### Scenario: Pedido vencido na fila
- **WHEN** o serviço de simulação consome um `simulation.run` cujo prazo já venceu
- **THEN** a simulação vai direto para `falhou` com motivo `"tempo_esgotado"` e nenhum `climate.series.build` é enviado

### Requirement: Falhas explicadas
A simulação SHALL falhar com um motivo, sem detalhes internos no evento:
- `"clima_indisponivel"` quando o clima responder `climate.series.failed` com esse motivo, repassando `datas_ausentes`;
- `"parametros_invalidos"` quando o clima responder `parametros_invalidos` ou o modelo rejeitar um valor;
- `"erro_interno"` para qualquer outra falha.

#### Scenario: Clima indisponível
- **WHEN** o serviço de clima publica `climate.series.failed` com motivo `"clima_indisponivel"` e duas `datas_ausentes`
- **THEN** a simulação vai para `falhou` com motivo `"clima_indisponivel"` e as mesmas duas `datas_ausentes`

#### Scenario: Clima rejeita parâmetros
- **WHEN** o serviço de clima publica `climate.series.failed` com motivo `"parametros_invalidos"`
- **THEN** a simulação vai para `falhou` com motivo `"parametros_invalidos"`

#### Scenario: Exceção no modelo
- **WHEN** o modelo lança uma exceção inesperada
- **THEN** a simulação vai para `falhou` com motivo `"erro_interno"` e o detalhe fica só no log

### Requirement: Pedido duplicado
Um `simulation.run` reentregue com o mesmo `message_id` SHALL NOT criar uma segunda simulação nem uma segunda execução do modelo.

#### Scenario: Reentrega do pedido
- **WHEN** o mesmo `simulation.run` é entregue duas vezes
- **THEN** existe uma única simulação e o modelo roda uma vez

### Requirement: Simulações simultâneas
Cada réplica do serviço SHALL executar no máximo `SIMULATION_CONCORRENCIA` modelos ao mesmo tempo (padrão 2); os demais pedidos aguardam na fila.

#### Scenario: Pico de pedidos
- **WHEN** 10 simulações são pedidas ao mesmo tempo com uma réplica
- **THEN** no máximo 2 ficam em `simulando` ao mesmo tempo e todas terminam
