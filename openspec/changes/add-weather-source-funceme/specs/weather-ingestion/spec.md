# Spec Delta

## ADDED Requirements

### Requirement: Fonte FUNCEME
O worker SHALL coletar as estações horárias publicadas pela FUNCEME com temperatura (°C), umidade (%), pressão (hPa) e chuva (mm), registrando a instituição de origem de cada estação e ignorando as instituições em `FUNCEME_SKIP_INSTITUICOES`.

#### Scenario: Estação de instituição ignorada
- **WHEN** `FUNCEME_SKIP_INSTITUICOES=INMET` e a FUNCEME publica uma estação do INMET
- **THEN** a estação não é registrada pela fonte `funceme`

#### Scenario: Estação própria
- **WHEN** a FUNCEME publica a hora 15:00 UTC de uma estação própria com temperatura 31,2 °C
- **THEN** a fonte `funceme` grava a observação com `temperatura_c` 31,2 e a instituição "FUNCEME" nos metadados da estação

### Requirement: Varredura da FUNCEME com orçamento
Cada execução da fonte FUNCEME SHALL parar ao atingir `FUNCEME_ORCAMENTO_S` segundos (padrão 540), e a seguinte continuar da estação onde a anterior parou.

#### Scenario: Orçamento da FUNCEME esgotado
- **WHEN** uma execução atinge 540 s
- **THEN** ela termina e a seguinte começa pela próxima estação não lida
