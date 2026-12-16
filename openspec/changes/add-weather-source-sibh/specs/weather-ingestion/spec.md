# Spec Delta

## ADDED Requirements

### Requirement: Fonte SIBH
O worker SHALL coletar os postos pluviométricos (chuva em mm) e fluviométricos (nível em cm) do SIBH, convertidos para hora UTC, na cadência padrão de 1 h, ignorando estações cujo dono está em `SIBH_SKIP_OWNERS`. Um lote de postos com erro da origem não impede os demais, e a execução fica `degradada`.

#### Scenario: Posto de dono ignorado
- **WHEN** o SIBH lista um posto cujo dono é CEMADEN e `SIBH_SKIP_OWNERS` contém CEMADEN
- **THEN** o posto não é registrado nem coletado pela fonte SIBH

#### Scenario: Posto próprio
- **WHEN** o SIBH lista um posto do DAEE com 6 leituras de 10 min de 1 mm numa hora
- **THEN** a fonte `sibh` registra a observação com `chuva_mm` 6,0

#### Scenario: Lote com erro
- **WHEN** um de 12 lotes de 10 postos responde HTTP 500 depois das retentativas
- **THEN** os postos dos outros 11 lotes são gravados e a saúde da fonte é `degradada`

#### Scenario: Cota absoluta descartada
- **WHEN** um posto fluviométrico do SIBH devolve o valor 83883 (cota absoluta, fora de -500 a 5000 cm)
- **THEN** a leitura é descartada e nenhuma observação de nível é registrada para ela

### Requirement: Quebra de contrato em fonte não documentada
Quando uma resposta de uma fonte sem documentação pública não tiver os campos esperados, a execução SHALL terminar com erro de contrato, sem gravar observações nem estações daquela execução, com saúde `falha`. O erro de contrato fica registrado em `clima.coleta_execucao.erro` e no log da falha.

#### Scenario: Campo renomeado pela origem
- **WHEN** a origem passa a devolver as leituras sem o campo de valor esperado
- **THEN** nenhuma observação daquela execução é gravada, a saúde da fonte é `falha` e `clima.coleta_execucao.erro` registra o erro de contrato
