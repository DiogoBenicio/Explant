# Spec Delta

## ADDED Requirements

### Requirement: Fonte SIBH
O worker SHALL coletar os postos pluviométricos (chuva em mm) e fluviométricos (nível em cm) do SIBH, convertidos para hora UTC, na cadência padrão de 1 h, ignorando estações cujo dono está em `SIBH_SKIP_OWNERS`.

#### Scenario: Posto de dono ignorado
- **WHEN** o SIBH lista um posto cujo dono é CEMADEN e `SIBH_SKIP_OWNERS` contém CEMADEN
- **THEN** o posto não é registrado nem coletado pela fonte SIBH

#### Scenario: Posto próprio
- **WHEN** o SIBH lista um posto do DAEE com 6 leituras de 10 min de 1 mm numa hora
- **THEN** a fonte `sibh` registra a observação com `chuva_mm` 6,0

### Requirement: Quebra de contrato em fonte não documentada
Quando a resposta de uma fonte sem documentação pública não tiver os campos esperados, a execução SHALL descartar aquela resposta inteira, registrar a saúde `falha` com motivo "contrato" e não gravar observações parciais dela.

#### Scenario: Campo renomeado pela origem
- **WHEN** a origem passa a devolver as leituras sem o campo de valor esperado
- **THEN** nenhuma observação daquela resposta é gravada e a saúde da fonte é `falha` com motivo "contrato"
