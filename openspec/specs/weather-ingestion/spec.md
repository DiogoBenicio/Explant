# weather-ingestion Specification

## Purpose

Coleta de forma contínua os dados horários das estações meteorológicas e hidrológicas governamentais, sem violar limites das origens, e os guarda e publica num modelo canônico único.

## Requirements

### Requirement: Observação horária canônica
Cada observação SHALL ser identificada por fonte, código da estação e hora UTC de início. Variáveis: `chuva_mm` (acumulado na hora), `temperatura_c`, `umidade_pct`, `pressao_hpa`, `vento_ms`, `vento_dir_graus` (médias), `radiacao_mj_m2` (acumulado), `nivel_cm` e `vazao_m3s` (última leitura). Variável ausente é nula.

#### Scenario: Leituras de 15 min agregadas
- **WHEN** uma estação informa 0,5 mm em cada uma das 4 leituras de 15 min de uma hora
- **THEN** a observação daquela hora tem `chuva_mm` 2,0

#### Scenario: Variável ausente no snapshot não apaga a hora
- **WHEN** uma estação tinha temperatura e pressão numa hora e o snapshot seguinte da mesma hora traz só a temperatura
- **THEN** a pressão da hora é mantida e a temperatura passa a ser a média das leituras da hora

#### Scenario: Código sentinela da origem
- **WHEN** a origem informa -999 ou 9999 para uma variável
- **THEN** a variável fica nula, e não com o valor sentinela

### Requirement: Faixas físicas
Valor fora da faixa física SHALL ser gravado como nulo, e a observação marcada `qualidade: "suspeita"`. Faixas: chuva de 0 a 200 mm/h; temperatura de -10 a 50 °C; umidade de 0 a 100 %; pressão de 800 a 1100 hPa; vento de 0 a 75 m/s.

#### Scenario: Chuva negativa
- **WHEN** a origem informa -3 mm numa hora
- **THEN** `chuva_mm` fica nulo e a observação fica marcada como suspeita

### Requirement: Hora corrente provisória
A observação da hora ainda aberta SHALL ser gravada com `completa: false` e atualizada a cada coleta. Ela passa a `completa: true` quando a hora fecha e a janela de coleta seguinte a confirma.

#### Scenario: Hora fechando
- **WHEN** a coleta das 10:05 UTC lê dados até 10:00 UTC
- **THEN** a hora 09:00 fica `completa: true` e a hora 10:00, se tiver dado, fica `completa: false`

### Requirement: Agendamento por fonte
Cada fonte habilitada SHALL coletar na cadência configurada no `.env` (`<FONTE>_CRON`). Uma fonte desabilitada (`<FONTE>_ENABLED=false`) não faz nenhuma requisição e, na partida do worker, publica `weather.source.health` com `habilitada: false` e status `desabilitada`.

#### Scenario: Fonte desabilitada
- **WHEN** `ALERTARIO_ENABLED=false` e o worker roda por 1 h
- **THEN** nenhuma requisição é feita ao Alerta Rio

#### Scenario: Saúde de fonte desabilitada
- **WHEN** o worker parte com `ALERTARIO_ENABLED=false`
- **THEN** um `weather.source.health` da fonte `alertario` é publicado com `habilitada: false` e status `desabilitada`

### Requirement: Credenciais ausentes
Uma fonte que exige credencial e está sem ela no `.env` SHALL ficar com status `sem_credencial` e não fazer requisições. Credenciais nunca aparecem em logs, eventos, erros ou respostas.

#### Scenario: Token vazio
- **WHEN** uma fonte que exige token está com o token vazio
- **THEN** a saúde da fonte informa `sem_credencial` e nenhuma requisição é feita

#### Scenario: Erro de autenticação
- **WHEN** a origem recusa a credencial
- **THEN** o log registra a falha sem o valor da credencial

### Requirement: Limite de requisições por origem
O worker SHALL respeitar `<FONTE>_RATE_POR_S` requisições por segundo por host (padrão 1). Diante de 429 ou 503, espera pelo menos o `Retry-After` antes da próxima requisição ao host, e faz até 3 retentativas com backoff exponencial e jitter.

#### Scenario: Origem pede espera
- **WHEN** a origem responde 429 com `Retry-After: 60`
- **THEN** a próxima requisição àquele host acontece 60 s depois ou mais

#### Scenario: Taxa respeitada
- **WHEN** o log de requisições de 2 h de operação é analisado
- **THEN** nenhuma janela de 1 s tem mais requisições a um host do que o limite configurado

### Requirement: Circuit breaker por fonte
Após `WEATHER_CB_LIMITE` falhas consecutivas (padrão 5), a fonte SHALL pausar por `WEATHER_CB_PAUSA_MIN` minutos (padrão 15), publicar saúde `degradada` e retomar sozinha depois da pausa.

#### Scenario: Origem fora do ar
- **WHEN** a origem falha 5 vezes seguidas
- **THEN** a fonte pausa por 15 min, a saúde fica `degradada` e a coleta é retomada depois

### Requirement: Janela sobreposta e idempotência
Cada coleta SHALL reler as últimas `WEATHER_JANELA_HORAS` horas (padrão 6), descartar leituras com fim fora de [agora − janela, agora + 10 min] e gravar por upsert em (fonte, estação, hora). Repetir uma coleta não duplica linhas; dado atrasado preenche a hora que faltava.

#### Scenario: Coleta repetida
- **WHEN** a mesma coleta roda duas vezes seguidas
- **THEN** o número de observações gravadas não muda

#### Scenario: Dado atrasado
- **WHEN** a origem publica com 2 h de atraso a chuva de uma hora que estava sem dado
- **THEN** a próxima coleta preenche aquela hora

#### Scenario: Dado fora da janela
- **WHEN** a origem informa uma leitura de meses atrás ou com fim mais de 10 min no futuro
- **THEN** a leitura é descartada e nenhuma partição é criada por causa dela

### Requirement: Publicação de observações
Observações novas ou alteradas SHALL ser publicadas em `weather.observation.collected`, em lotes de até `WEATHER_LOTE_EVENTO` (padrão 500). Observações inalteradas não são republicadas.

#### Scenario: Nada mudou
- **WHEN** uma coleta não encontra nenhuma observação nova ou alterada
- **THEN** nenhum `weather.observation.collected` é publicado

### Requirement: Catálogo de estações
Uma estação nova ou com metadados alterados SHALL ser publicada em `weather.station.discovered` com fonte, código, nome, latitude e longitude (graus decimais, WGS84), tipo, município e UF, quando a origem os informar.

#### Scenario: Estação nova
- **WHEN** a origem passa a listar uma estação desconhecida
- **THEN** um `weather.station.discovered` é publicado antes das observações dela

### Requirement: Saúde da fonte
Cada execução de coleta SHALL registrar início, fim, requisições, observações gravadas e erros. Ao terminar, publica `weather.source.health` com status `ok`, `degradada`, `falha` ou `sem_credencial` (`desabilitada` só na partida de fonte desligada) e o instante do último sucesso.

#### Scenario: Execução bem-sucedida
- **WHEN** uma coleta termina sem erro
- **THEN** a saúde da fonte é `ok` com o último sucesso atualizado

### Requirement: Retenção
O banco do clima SHALL manter as observações horárias por `WEATHER_RETENCAO_DIAS` dias (padrão 730) e descartar o que for mais antigo, por partição mensal: o mês só é descartado quando termina há mais de `WEATHER_RETENCAO_DIAS` dias, então um dado pode ficar até cerca de 30 dias além do prazo.

#### Scenario: Dado vencido
- **WHEN** existem observações de um mês que terminou há mais de 730 dias
- **THEN** a rotina de retenção remove essa partição sem afetar as mais recentes

### Requirement: Fonte Alerta Rio
O worker SHALL coletar as estações pluviométricas e meteorológicas do Alerta Rio (XML público, hora local UTC−3) na cadência padrão de 15 min. A chuva vem do acumulado móvel de 60 min (`h01`) e o instante do fim da leitura (`hora`); a leitura com fim t vai para a hora UTC floor(t − 1 s). Das estações meteorológicas entram temperatura, umidade e pressão. Os demais acumulados do XML são ignorados.

#### Scenario: Leitura do XML
- **WHEN** o XML traz uma estação com `h01` de 3,2 mm e `hora` 14:15 (hora local)
- **THEN** a estação é registrada como fonte `alertario`, UF RJ, e a hora 17:00 UTC recebe `chuva_mm` 3,2 com `completa: false`

#### Scenario: Leitura no fim da hora
- **WHEN** o XML traz `h01` de 4,0 mm com `hora` 15:00 (hora local)
- **THEN** a hora 17:00 UTC recebe `chuva_mm` 4,0 e a hora 18:00 UTC não recebe essa leitura

#### Scenario: XML malicioso
- **WHEN** a resposta contém declaração DOCTYPE ou entidade externa
- **THEN** a resposta é rejeitada sem ser processada e a execução registra o erro
