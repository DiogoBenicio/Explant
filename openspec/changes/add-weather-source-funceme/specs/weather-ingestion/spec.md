# Spec Delta

## ADDED Requirements

### Requirement: Fonte FUNCEME
O worker SHALL coletar as estações horárias publicadas pela FUNCEME com temperatura (°C), umidade (%), pressão (hPa) e chuva (mm), convertidas para hora UTC, registrando a instituição de origem de cada estação e ignorando as instituições em `FUNCEME_SKIP_INSTITUICOES`. Resposta fora do formato esperado encerra a execução com erro de contrato, sem gravar nada dela.

#### Scenario: Estação de instituição ignorada
- **WHEN** `FUNCEME_SKIP_INSTITUICOES=INMET` e a FUNCEME publica uma estação do INMET
- **THEN** a estação não é registrada pela fonte `funceme`

#### Scenario: Estação própria
- **WHEN** a FUNCEME publica, para uma estação própria, a leitura horária que termina às 16:00 UTC com temperatura 31,2 °C
- **THEN** a fonte `funceme` grava a hora 15:00 UTC com `temperatura_c` 31,2 e a instituição "FUNCEME" nos metadados da estação

#### Scenario: Resposta da FUNCEME fora do formato
- **WHEN** a série de uma estação vem sem o campo de valor esperado
- **THEN** nenhuma observação daquela execução é gravada, a saúde é `falha` e `clima.coleta_execucao.erro` registra o erro de contrato

### Requirement: Varredura da FUNCEME com orçamento
Cada execução da fonte FUNCEME SHALL parar de iniciar estações até 60 s antes de `FUNCEME_ORCAMENTO_S` (padrão 540, declarado pela própria fonte) e terminar em até `FUNCEME_ORCAMENTO_S` segundos. A seguinte continua da estação onde a anterior parou. Uma estação com erro da origem é pulada sem travar a varredura.

#### Scenario: Orçamento da FUNCEME esgotado
- **WHEN** uma execução chega a 480 s
- **THEN** ela grava o que leu e termina em até 540 s, e a seguinte começa pela próxima estação não lida

#### Scenario: Estação da FUNCEME com erro
- **WHEN** a série de uma estação responde HTTP 500 depois das retentativas
- **THEN** a varredura segue para a próxima e a saúde da execução é `degradada`

### Requirement: Período da série da FUNCEME
A consulta da série de cada estação SHALL pedir à FUNCEME o período da janela de coleta da fonte, em horas arredondadas para cima (`<N>h`), de modo que a série cubra a janela relida pelo núcleo.

#### Scenario: Período acompanha a janela
- **WHEN** a janela de coleta da FUNCEME é de 6 h (padrão) e depois passa a 24 h por `FUNCEME_JANELA_HORAS`
- **THEN** a série é pedida com `periodo=6h` e depois com `periodo=24h`

### Requirement: Catálogo de reserva da FUNCEME
Se a descoberta de estações da FUNCEME falhar, a coleta SHALL usar o último catálogo obtido com sucesso nos últimos 7 dias, com saúde `degradada`, varrendo as estações pelos códigos guardados sem sobrescrever os metadados já gravados (a reserva guarda só código e instituição, no máximo 10 000 estações, e cabe sempre no limite de 1 MB do estado). Sem catálogo de reserva válido, a execução termina com erro.

#### Scenario: Descoberta indisponível
- **WHEN** a descoberta falha e há um catálogo de 3 dias atrás
- **THEN** a coleta segue com ele, a fonte não regrava nome nem posição das estações e a saúde da fonte fica `degradada`

#### Scenario: Sem reserva da FUNCEME
- **WHEN** a descoberta falha e o último catálogo tem 8 dias
- **THEN** a execução termina com erro e nenhuma série é consultada
