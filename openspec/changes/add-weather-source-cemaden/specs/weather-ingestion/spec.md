# Spec Delta

## ADDED Requirements

### Requirement: Fonte CEMADEN
O worker SHALL coletar os pluviômetros automáticos do CEMADEN (leituras de 10 min) das UFs em `CEMADEN_UFS` (vazio = todas), convertidos para chuva horária em mm (sensor 10), com temperatura (sensor 60, °C) e umidade (sensor 90, %) quando a estação as informa, na cadência padrão de 20 min. Uma UF com erro da origem não impede as demais, e a execução fica `degradada`. As UFs são consultadas em rodízio, a partir da seguinte à última concluída.

#### Scenario: Seis leituras na hora
- **WHEN** um pluviômetro informa 6 leituras de 10 min com 0,4 mm cada numa hora
- **THEN** a observação daquela hora tem `chuva_mm` 2,4

#### Scenario: UF fora da configuração
- **WHEN** `CEMADEN_UFS=RJ,SP`
- **THEN** só estações do RJ e de SP são coletadas

#### Scenario: Temperatura e umidade
- **WHEN** a estação informa o sensor 60 com 27,5 °C e o sensor 90 com 80 % na hora da chuva
- **THEN** a observação daquela hora tem `temperatura_c` 27,5 e `umidade_pct` 80

#### Scenario: Rodízio de UFs
- **WHEN** a execução anterior concluiu a UF RJ e o orçamento acabou antes das demais
- **THEN** a execução seguinte começa pela UF depois de RJ na lista configurada

#### Scenario: UF fora do formato
- **WHEN** a PED devolve para uma UF só registros sem `id_sensor`, estação ou hora legíveis
- **THEN** a execução termina com `falha` e erro de contrato, e o rodízio segue na UF seguinte na próxima execução

#### Scenario: Registros ilegíveis
- **WHEN** alguns registros de uma UF têm `id_sensor`, estação ou hora ilegíveis e os demais são válidos
- **THEN** os ilegíveis são descartados e contados num único log da execução, e os válidos são gravados

#### Scenario: UF com erro
- **WHEN** `CEMADEN_UFS=RJ,SP` e a consulta de SP responde HTTP 500 depois das retentativas
- **THEN** as estações do RJ são gravadas e a saúde da fonte é `degradada`

### Requirement: Token temporário do CEMADEN
O worker SHALL obter o token do CEMADEN com a credencial do `.env`, reutilizá-lo entre execuções até 120 s antes de expirar, e renovar uma única vez por execução quando a origem responder 401 ou 403. Nunca guarda token vazio ou prestes a expirar, e o token nunca é gravado no banco.

#### Scenario: Token reutilizado
- **WHEN** duas execuções da coleta acontecem dentro da validade do token
- **THEN** só um pedido de token é feito

#### Scenario: Token recusado
- **WHEN** a origem responde 401 com um token ainda dentro da validade
- **THEN** o worker pede um token novo e repete a chamada uma vez; se falhar de novo, a execução termina com saúde `falha`

#### Scenario: Senha errada
- **WHEN** a credencial do `.env` é recusada no pedido de token
- **THEN** a saúde da fonte é `falha`, `clima.coleta_execucao.erro` registra o erro de autenticação com o host, o log `falha_autenticacao` é emitido, e nenhum log, evento ou registro de execução contém e-mail, senha ou token
