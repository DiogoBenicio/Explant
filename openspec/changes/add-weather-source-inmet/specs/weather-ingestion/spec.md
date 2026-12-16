# Spec Delta

## ADDED Requirements

### Requirement: Fonte INMET
O worker SHALL coletar as estações automáticas do INMET com `INMET_TOKEN`, já horárias em UTC, mapeando temperatura (°C), umidade (%), pressão (hPa), vento (m/s e graus), radiação (convertida de kJ/m² para MJ/m², negativa vira 0) e chuva (mm), na cadência padrão de 1 h. A medição informada às HH:00 UTC fecha o intervalo e vai para a hora que começa uma hora antes.

#### Scenario: Hora completa do INMET
- **WHEN** o INMET informa a medição das 12:00 UTC de uma estação com radiação 1800 kJ/m²
- **THEN** a observação da hora 11:00 UTC tem `radiacao_mj_m2` 1,8 e as demais variáveis nas unidades canônicas

#### Scenario: Valor ausente do INMET
- **WHEN** o INMET informa uma variável como nula ou 9999
- **THEN** a variável fica nula na observação

### Requirement: Erros e token do INMET
Uma estação do INMET com erro da origem SHALL ser pulada sem impedir as demais, e a execução fica `degradada`. O token nunca aparece em log, evento ou registro de execução.

#### Scenario: Estação do INMET com erro
- **WHEN** 1 de 600 estações responde HTTP 404
- **THEN** as demais são gravadas e a saúde da fonte é `degradada`

#### Scenario: Resposta ruim de uma estação do INMET
- **WHEN** a resposta de 1 de 600 estações é um objeto de erro, HTML ou vazia, com HTTP 200
- **THEN** a estação é pulada como falha de item, as demais são gravadas, a saúde da fonte é `degradada`, o rodízio segue para a estação seguinte e o corpo recebido não aparece em log nem em motivo

#### Scenario: Token fora dos registros
- **WHEN** a origem recusa o token com 401
- **THEN** a saúde é `falha`, `clima.coleta_execucao.erro` registra o erro de autenticação com o host, e nenhum log, evento ou registro de execução contém o token

### Requirement: Parceria INMET/Alerta Rio
Com `INMET_ALERTARIO_ENABLED=true` e `INMET_ALERTARIO_URL` preenchida, o worker SHALL coletar as estações da parceria como fonte `inmet-alertario`. Desabilitada, ou com a URL vazia, não faz requisições.

#### Scenario: Parceria desabilitada
- **WHEN** `INMET_ALERTARIO_ENABLED=false`
- **THEN** nenhuma requisição é feita à parceria e a saúde da fonte informa `desabilitada`

#### Scenario: Parceria sem endpoint
- **WHEN** `INMET_ALERTARIO_ENABLED=true` e `INMET_ALERTARIO_URL` está vazia
- **THEN** nenhuma requisição é feita à parceria e a saúde da fonte informa `sem_credencial`

### Requirement: Equivalência entre fontes
Uma estação nova de uma fonte, a até 200 m de uma estação já registrada por outra fonte e com nome equivalente após normalização (sem acentos, caixa, pontuação e os prefixos "estação", "est", "pcd" e "posto"), SHALL ser publicada com `metadados.equivalente_a` apontando para a estação já registrada (`<fonte>:<código>`), sem encadear vínculos. O formato do evento `weather.station.discovered` não muda.

#### Scenario: Mesma estação em duas fontes
- **WHEN** a estação "Tijuca" da parceria é descoberta a 50 m da estação "TIJUCA" já registrada pela fonte `alertario`
- **THEN** a estação da parceria é publicada com `metadados.equivalente_a` igual a `alertario:<código>`

#### Scenario: Estações vizinhas diferentes
- **WHEN** duas estações estão a 150 m mas com nomes diferentes
- **THEN** nenhuma equivalência é criada

#### Scenario: Sem encadeamento
- **WHEN** a estação já registrada tem `metadados.equivalente_a` igual a `alertario:X`
- **THEN** a estação nova equivalente a ela aponta para `alertario:X`
