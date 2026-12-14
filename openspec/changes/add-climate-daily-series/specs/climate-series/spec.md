# Spec Delta

## Purpose

Monta, sob demanda, a série climática diária de um ponto (temperaturas, chuva, radiação e ET0) para o modelo de cultura, combinando estações próximas e a NASA POWER.

## ADDED Requirements

### Requirement: Comando de série diária
Ao receber `climate.series.build` com `latitude`, `longitude`, `inicio` e `fim` (datas AAAA-MM-DD), o serviço SHALL publicar `climate.series.ready` com um registro por dia do intervalo, com o mesmo `correlation_id` do comando.

#### Scenario: Série montada
- **WHEN** chega um comando de 2024-10-15 a 2025-03-15 para um ponto válido
- **THEN** é publicado `climate.series.ready` com 152 registros diários e o `correlation_id` do comando

### Requirement: Campos do dia
Cada registro diário SHALL ter `data`, `tmax_c`, `tmin_c`, `chuva_mm` (total do dia), `rs_mj_m2` (radiação do dia), `et0_mm` e `origem` por variável (`"estacoes:<n>"` ou `"nasa_power"`). O dia é o dia civil de Brasília (UTC−3).

#### Scenario: Origem mista
- **WHEN** um dia tem temperatura de 2 estações no raio, mas nenhuma radiação de estação
- **THEN** `origem.tmax_c` é `"estacoes:2"` e `origem.rs_mj_m2` é `"nasa_power"`

### Requirement: Fusão com estações
Para cada dia e variável, o serviço SHALL usar a média das estações a até `CLIMATE_RAIO_KM` km (padrão 30) com pelo menos `CLIMATE_COBERTURA_MIN_HORAS` horas válidas (padrão 20) naquele dia. Sem estação que atenda, usa a NASA POWER.

#### Scenario: Estação com dia incompleto
- **WHEN** a única estação do raio tem 15 horas de temperatura num dia
- **THEN** a temperatura daquele dia vem da NASA POWER

#### Scenario: Sem estação no raio
- **WHEN** não há estação a até 30 km
- **THEN** todas as variáveis de todos os dias vêm da NASA POWER

### Requirement: ET0 compatível com a simulação atual
A ET0 diária SHALL ser calculada por `0.0023 × (Tmédia + 17.8) × √(Tmax − Tmin) × (Rs × 0.408)` (mm/dia), com os valores fundidos do dia.

#### Scenario: Dia de exemplo
- **WHEN** um dia tem Tmax 30 °C, Tmin 20 °C e Rs 20 MJ/m²/dia
- **THEN** `et0_mm` é aproximadamente 2,54

### Requirement: Falhas da série
O serviço SHALL publicar `climate.series.failed` com `motivo` quando não conseguir montar a série: `"parametros_invalidos"` (coordenada fora da faixa, `inicio` depois de `fim`, intervalo acima de 400 dias ou `fim` no futuro) ou `"clima_indisponivel"` (NASA POWER falha, ou não responde em `NASA_POWER_TIMEOUT_S`, com dia sem estação).

#### Scenario: Intervalo invertido
- **WHEN** `inicio` é depois de `fim`
- **THEN** é publicado `climate.series.failed` com `motivo` `"parametros_invalidos"`

#### Scenario: NASA fora e dia sem estação
- **WHEN** a NASA POWER não responde em 30 s e algum dia não tem estação
- **THEN** é publicado `climate.series.failed` com `motivo` `"clima_indisponivel"`

#### Scenario: NASA com dia ausente
- **WHEN** a NASA POWER devolve -999 para um dia sem estação
- **THEN** é publicado `climate.series.failed` com `motivo` `"clima_indisponivel"` e a lista de datas ausentes

### Requirement: Cache da NASA POWER
Respostas da NASA POWER SHALL ser reutilizadas por ponto (arredondado a 0,5°) e dia: por 24 h para dias dos últimos 90 dias e sem prazo para dias mais antigos.

#### Scenario: Pedido repetido
- **WHEN** dois comandos iguais chegam com 1 h de intervalo, para um período de 2023
- **THEN** a NASA POWER é consultada só no primeiro
