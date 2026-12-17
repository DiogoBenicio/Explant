# read-projection Specification

## Purpose

Define o banco principal como modelo de leitura (CQRS): ele é escrito só a partir de eventos e lido pelo gateway, com atraso medido.

## Requirements

### Requirement: Projeção escrita só por eventos
O schema de leitura do banco principal SHALL ser escrito apenas pelo serviço de projeção, a partir de eventos. Os demais serviços só leem.

#### Scenario: Escrita indevida
- **WHEN** o papel do gateway tenta inserir no schema de leitura
- **THEN** o banco nega a operação por falta de permissão

### Requirement: Projeção do evento de teste
Cada evento `pipeline.ping` SHALL gerar um registro de leitura com `message_id`, `occurred_at` e o instante em que foi projetado.

#### Scenario: Ping projetado
- **WHEN** um `pipeline.ping` é publicado
- **THEN** o registro correspondente aparece no schema de leitura

### Requirement: Atraso da projeção
A projeção SHALL registrar o atraso de cada evento (instante projetado − `occurred_at`). Em operação normal, ele fica em até 5 s.

#### Scenario: Operação normal
- **WHEN** 100 eventos de teste são publicados com todos os serviços saudáveis
- **THEN** o atraso registrado de cada um é de até 5 s

### Requirement: Projeção de estações e observações
O serviço de projeção SHALL manter no schema de leitura as estações, as observações horárias e a saúde das fontes a partir dos eventos `weather.*`, por upsert na chave natural.

#### Scenario: Lote projetado
- **WHEN** um `weather.observation.collected` com 500 observações é publicado
- **THEN** as 500 observações aparecem no schema de leitura

#### Scenario: Evento duplicado
- **WHEN** o mesmo lote é entregue duas vezes
- **THEN** o schema de leitura não tem linhas duplicadas

### Requirement: Eventos fora de ordem
A projeção SHALL ignorar um evento de observação ou estação cujo `occurred_at` seja mais antigo que o da versão já projetada daquela chave.

#### Scenario: Versão antiga chega depois
- **WHEN** a versão de uma observação das 10:05 chega depois da versão das 10:20
- **THEN** a projeção mantém os valores da versão das 10:20

### Requirement: Projeção das simulações
O serviço de projeção SHALL manter no schema de leitura, a partir dos eventos `simulation.*`, o estado atual de cada simulação, os instantes de cada transição numerados pelo `seq` do evento e o resultado ou o erro final, e SHALL apagar simulações com mais de 7 dias.

#### Scenario: Simulação concluída projetada
- **WHEN** um `simulation.completed` é publicado
- **THEN** a simulação aparece na leitura com `status` "concluida" e o resultado completo

#### Scenario: Transição fora de ordem
- **WHEN** o evento de `clima_solicitado` chega depois do `simulation.completed`
- **THEN** o estado projetado continua "concluida" e a transição `clima_solicitado` é registrada com seu `seq`

#### Scenario: Retenção das simulações
- **WHEN** o job diário roda e há simulação atualizada há mais de 7 dias
- **THEN** ela é apagada da leitura
