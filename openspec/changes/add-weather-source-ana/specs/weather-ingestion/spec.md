# Spec Delta

## ADDED Requirements

### Requirement: Fonte ANA
O worker SHALL coletar as estações telemétricas da ANA (acesso público, sem credencial) com chuva (mm), nível (cm) e vazão (m³/s), convertidas para hora UTC, em execuções de hora em hora (padrão `ANA_CRON`), relendo as últimas `ANA_JANELA_HORAS` horas (padrão 24, declarado pela própria fonte).

#### Scenario: Estação com chuva e nível
- **WHEN** a ANA informa leituras de 15 min de chuva e nível de uma estação
- **THEN** a observação horária tem `chuva_mm` somado na hora e `nivel_cm` com a última leitura da hora

#### Scenario: Resposta sem dados
- **WHEN** a ANA responde sem leituras para uma estação na janela
- **THEN** nenhuma observação é gravada para ela e a execução continua com as demais

#### Scenario: Leitura de 20 h atrás
- **WHEN** a ANA informa uma leitura de 20 h atrás de uma estação lida pela primeira vez no ciclo
- **THEN** a leitura é gravada (a janela da ANA é de 24 h)

### Requirement: Varredura da ANA com orçamento
Cada execução da fonte ANA SHALL parar de iniciar estações até 60 s antes de `ANA_ORCAMENTO_S` (padrão 540, declarado pela própria fonte) e terminar em até `ANA_ORCAMENTO_S` segundos. A seguinte continua da estação onde a anterior parou, até cobrir o catálogo e recomeçar. Uma estação com erro da origem é pulada sem travar a varredura.

#### Scenario: Orçamento esgotado
- **WHEN** uma execução chega a 480 s depois de ler parte das estações
- **THEN** ela grava o que leu e termina em até 540 s, e a execução seguinte começa pela próxima estação não lida

#### Scenario: Estação com erro na varredura
- **WHEN** uma estação responde HTTP 500 depois das retentativas
- **THEN** a varredura segue para a próxima, a saúde da execução é `degradada` e a execução seguinte não volta àquela estação antes de fechar o ciclo

### Requirement: Estações paradas da ANA
Uma estação da ANA sem dados há mais de 15 dias SHALL ser pulada por 24 h antes de nova tentativa.

#### Scenario: Estação desativada de fato
- **WHEN** uma estação não tem dados há 20 dias
- **THEN** ela é pulada nas execuções das próximas 24 h

### Requirement: Catálogo de reserva da ANA
Se a lista de estações da ANA falhar, a coleta SHALL usar o último catálogo obtido com sucesso nos últimos 7 dias, e a saúde fica `degradada`. Sem catálogo de reserva válido, a execução termina com erro.

#### Scenario: Catálogo indisponível
- **WHEN** a chamada do catálogo falha e há um catálogo de 2 dias atrás
- **THEN** a coleta segue com o catálogo de 2 dias atrás e a saúde da fonte fica `degradada`

#### Scenario: Catálogo acima do teto ou acesso recusado
- **WHEN** a resposta do catálogo passa do teto de tamanho da fonte, ou a origem o recusa com 401/403, e há um catálogo de reserva válido
- **THEN** a execução termina com erro (sem usar a reserva) e nenhuma estação é consultada

#### Scenario: Sem catálogo de reserva
- **WHEN** a chamada do catálogo falha e o último catálogo tem 8 dias
- **THEN** a execução termina com erro e nenhuma estação é consultada
