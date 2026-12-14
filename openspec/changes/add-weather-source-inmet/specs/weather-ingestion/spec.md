# Spec Delta

## ADDED Requirements

### Requirement: Fonte INMET
O worker SHALL coletar as estações automáticas do INMET com `INMET_TOKEN`, já horárias em UTC, mapeando temperatura (°C), umidade (%), pressão (hPa), vento (m/s e graus), radiação (convertida de kJ/m² para MJ/m²) e chuva (mm), na cadência padrão de 1 h.

#### Scenario: Hora completa do INMET
- **WHEN** o INMET informa a hora 12:00 UTC de uma estação com radiação 1800 kJ/m²
- **THEN** a observação tem `radiacao_mj_m2` 1,8 e as demais variáveis nas unidades canônicas

#### Scenario: Valor ausente do INMET
- **WHEN** o INMET informa uma variável como nula ou 9999
- **THEN** a variável fica nula na observação

### Requirement: Parceria INMET/Alerta Rio
Com `INMET_ALERTARIO_ENABLED=true` e `INMET_ALERTARIO_URL` preenchida, o worker SHALL coletar as estações da parceria como fonte `inmet-alertario`. Desabilitada, não faz requisições.

#### Scenario: Parceria desabilitada
- **WHEN** `INMET_ALERTARIO_ENABLED=false`
- **THEN** nenhuma requisição é feita à parceria e a saúde da fonte informa `desabilitada`

### Requirement: Equivalência entre fontes
Uma estação de uma fonte a até 200 m de uma estação de outra fonte, e com nome equivalente após normalização (sem acentos, caixa e prefixos), SHALL ser publicada com `equivalente_a` apontando para a estação da fonte original.

#### Scenario: Mesma estação em duas fontes
- **WHEN** a estação "Tijuca" da parceria está a 50 m da estação "TIJUCA" da fonte `alertario`
- **THEN** a estação da parceria é publicada com `equivalente_a` igual a `alertario:<código>`

#### Scenario: Estações vizinhas diferentes
- **WHEN** duas estações estão a 150 m mas com nomes diferentes
- **THEN** nenhuma equivalência é criada
