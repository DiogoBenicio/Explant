# Spec Delta

## Purpose

Executa a simulação de safra de forma assíncrona e orquestrada: obtém o clima, roda o modelo de cultura e publica cada mudança de estado até o resultado ou a falha explicada.

## ADDED Requirements

### Requirement: Estados da simulação
Cada simulação SHALL passar pelos estados `recebida`, `clima_solicitado`, `simulando` e termina em `concluida` ou `falhou`, publicando `simulation.status_changed` a cada transição e `simulation.completed` ou `simulation.failed` no fim.

#### Scenario: Caminho feliz
- **WHEN** uma simulação válida é pedida e clima e modelo funcionam
- **THEN** são publicadas, em ordem, as transições `recebida`, `clima_solicitado`, `simulando` e um `simulation.completed`

### Requirement: Orquestração do clima
Ao receber `simulation.run`, o serviço SHALL resolver a região no catálogo e enviar `climate.series.build` com a latitude, a longitude e o período da simulação, mantendo o `correlation_id` do pedido.

#### Scenario: Região resolvida
- **WHEN** chega `simulation.run` da região 60
- **THEN** é enviado `climate.series.build` com as coordenadas da região 60 e o mesmo `correlation_id`

### Requirement: Resultado equivalente ao da simulação atual
Com a série climática pronta, o serviço SHALL rodar o modelo com os mesmos parâmetros e semântica da simulation-api (`crop`, `agua`, `daily`) e publicar em `simulation.completed` um resultado com o mesmo formato do corpo de sucesso da simulation-api (`crescimento` e `solo`).

#### Scenario: Equivalência com a Lambda
- **WHEN** a região 60 é simulada de 2024-10-15 a 2025-03-15 com clima 100 % da NASA POWER
- **THEN** `solo.prod` difere em até 1 % do valor da simulation-api para os mesmos parâmetros

### Requirement: Tempo máximo da saga
Uma simulação que não termine em `SIMULATION_SAGA_TIMEOUT_S` segundos (padrão 180) SHALL ir para `falhou` com motivo `"tempo_esgotado"`. Mensagens que chegarem depois para ela são ignoradas.

#### Scenario: Clima não responde
- **WHEN** o serviço de clima está parado e passam 180 s
- **THEN** a simulação vai para `falhou` com motivo `"tempo_esgotado"`

#### Scenario: Resposta tardia
- **WHEN** a série chega depois que a simulação já falhou por tempo
- **THEN** a simulação continua em `falhou` e o modelo não é executado

### Requirement: Falhas explicadas
A simulação SHALL falhar com motivo `"clima_indisponivel"` quando o clima responder `climate.series.failed`, `"parametros_invalidos"` quando o modelo rejeitar um valor, e `"erro_interno"` para qualquer outra falha, sem detalhes internos no evento.

#### Scenario: Clima indisponível
- **WHEN** o serviço de clima publica `climate.series.failed` com motivo `"clima_indisponivel"`
- **THEN** a simulação vai para `falhou` com motivo `"clima_indisponivel"`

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
