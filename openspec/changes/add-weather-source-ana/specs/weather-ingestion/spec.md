# Spec Delta

## ADDED Requirements

### Requirement: Fonte ANA
O worker SHALL coletar as estações telemétricas da ANA (acesso público) com chuva (mm), nível (cm) e vazão (m³/s), convertidas para hora UTC, em execuções de hora em hora (padrão `ANA_CRON`).

#### Scenario: Estação com chuva e nível
- **WHEN** a ANA informa leituras de 15 min de chuva e nível de uma estação
- **THEN** a observação horária tem `chuva_mm` somado na hora e `nivel_cm` com a última leitura da hora

#### Scenario: Resposta sem dados
- **WHEN** a ANA responde sem leituras para uma estação na janela
- **THEN** nenhuma observação é gravada para ela e a execução continua com as demais

### Requirement: Varredura da ANA com orçamento
Cada execução da fonte ANA SHALL parar ao atingir `ANA_ORCAMENTO_S` segundos (padrão 540) e a seguinte continuar da estação onde a anterior parou, até cobrir o catálogo e recomeçar.

#### Scenario: Orçamento esgotado
- **WHEN** uma execução atinge 540 s após ler parte das estações
- **THEN** ela termina, e a execução seguinte começa pela próxima estação não lida

### Requirement: Estações paradas da ANA
Uma estação da ANA sem dados há mais de 15 dias SHALL ser pulada por 24 h antes de nova tentativa.

#### Scenario: Estação desativada de fato
- **WHEN** uma estação não tem dados há 20 dias
- **THEN** ela é pulada nas execuções das próximas 24 h

### Requirement: Catálogo de reserva da ANA
Se a lista de estações da ANA falhar, a coleta SHALL usar o último catálogo obtido com sucesso nos últimos 7 dias.

#### Scenario: Catálogo indisponível
- **WHEN** a chamada do catálogo falha e há um catálogo de 2 dias atrás
- **THEN** a coleta segue com o catálogo de 2 dias atrás e a saúde da fonte fica `degradada`
