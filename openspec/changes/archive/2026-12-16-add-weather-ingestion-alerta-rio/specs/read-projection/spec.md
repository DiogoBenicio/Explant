# Spec Delta

## ADDED Requirements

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
