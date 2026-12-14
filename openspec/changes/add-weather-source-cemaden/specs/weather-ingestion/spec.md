# Spec Delta

## ADDED Requirements

### Requirement: Fonte CEMADEN
O worker SHALL coletar os pluviômetros automáticos do CEMADEN (leituras de 10 min) das UFs em `CEMADEN_UFS` (vazio = todas), convertidos para chuva horária em mm, na cadência padrão de 20 min.

#### Scenario: Seis leituras na hora
- **WHEN** um pluviômetro informa 6 leituras de 10 min com 0,4 mm cada numa hora
- **THEN** a observação daquela hora tem `chuva_mm` 2,4

#### Scenario: UF fora da configuração
- **WHEN** `CEMADEN_UFS=RJ,SP`
- **THEN** só estações do RJ e de SP são coletadas

### Requirement: Token temporário do CEMADEN
O worker SHALL obter o token do CEMADEN com a credencial do `.env`, reutilizá-lo até 120 s antes de expirar, e renovar uma única vez quando a origem responder 401 ou 403. Nunca guarda token vazio ou prestes a expirar.

#### Scenario: Token reutilizado
- **WHEN** duas coletas acontecem dentro da validade do token
- **THEN** só um pedido de token é feito

#### Scenario: Token recusado
- **WHEN** a origem responde 401 com um token ainda dentro da validade
- **THEN** o worker pede um token novo e repete a chamada uma vez; se falhar de novo, a execução termina com saúde `falha`

#### Scenario: Senha errada
- **WHEN** a credencial do `.env` é recusada
- **THEN** a saúde da fonte é `falha` com motivo "credencial recusada" e nenhum log contém e-mail, senha ou token
