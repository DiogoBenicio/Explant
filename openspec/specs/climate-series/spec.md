# climate-series Specification

## Purpose

Monta, sob demanda, a série climática diária de um ponto (temperaturas, chuva, radiação e ET0) para o modelo de cultura, combinando estações próximas e a NASA POWER.

## Requirements

### Requirement: Comando de série diária
Ao receber `climate.series.build` com `latitude`, `longitude`, `inicio` e `fim` (datas AAAA-MM-DD), o serviço SHALL publicar `climate.series.ready` com um registro por dia do intervalo, com o mesmo `correlation_id` do comando. Um comando repetido (mesmo `message_id`) não gera nova publicação.

#### Scenario: Série montada
- **WHEN** chega um comando de 2024-10-15 a 2025-03-15 para um ponto válido
- **THEN** é publicado `climate.series.ready` com 152 registros diários e o `correlation_id` do comando

### Requirement: Campos do dia
Cada registro diário SHALL ter `data`, `tmax_c`, `tmin_c`, `chuva_mm` (total do dia), `rs_mj_m2` (radiação do dia), `et0_mm` e `origem` por variável (`"estacoes:<n>"` ou `"nasa_power"`). O dia é o dia civil de Brasília (UTC−3): as horas UTC de início de D 03:00 até D+1 02:00.

#### Scenario: Origem mista
- **WHEN** um dia tem temperatura de 2 estações no raio, mas nenhuma radiação de estação
- **THEN** `origem.tmax_c` é `"estacoes:2"` e `origem.rs_mj_m2` é `"nasa_power"`

### Requirement: Fusão com estações
Para cada dia e variável, o serviço SHALL usar a média das estações a até `CLIMATE_RAIO_KM` km (padrão 30) com pelo menos `CLIMATE_COBERTURA_MIN_HORAS` horas válidas (padrão 20) naquele dia. Hora válida é hora completa, com qualidade `ok` e a variável não nula; na radiação, zero conta como valor. Sem estação que atenda, usa a NASA POWER.

#### Scenario: Estação com dia incompleto
- **WHEN** a única estação do raio tem 15 horas de temperatura num dia
- **THEN** a temperatura daquele dia vem da NASA POWER

#### Scenario: Radiação nula à noite
- **WHEN** a única estação do raio grava radiação nula nas 12 horas da noite e valores nas outras 12
- **THEN** a radiação daquele dia vem da NASA POWER

#### Scenario: Sem estação no raio
- **WHEN** não há estação a até 30 km
- **THEN** todas as variáveis de todos os dias vêm da NASA POWER

### Requirement: ET0 compatível com a simulação atual
A ET0 diária SHALL ser calculada por `0.0023 × (Tmédia + 17.8) × √(Tmax − Tmin) × (Rs × 0.408)` (mm/dia), com Tmédia = (Tmax + Tmin) / 2 e os valores fundidos do dia.

#### Scenario: Dia de exemplo
- **WHEN** um dia tem Tmax 30 °C, Tmin 20 °C e Rs 20 MJ/m²/dia
- **THEN** `et0_mm` é aproximadamente 2,54

### Requirement: Falhas da série
O serviço SHALL publicar `climate.series.failed` com `motivo` quando não conseguir montar a série, sem retentativa: `"parametros_invalidos"` (comando fora dos parâmetros aceitos) ou `"clima_indisponivel"` (algum dia ficou sem dado). Em `clima_indisponivel`, `datas_ausentes` lista só os dias que ficaram sem dado: os cobertos por estação ou cache não entram.

#### Scenario: NASA fora e dia sem estação
- **WHEN** a NASA POWER não responde em 30 s e algum dia não tem estação
- **THEN** é publicado `climate.series.failed` com `motivo` `"clima_indisponivel"`, sem retentativa do comando

#### Scenario: NASA fora com parte dos dias no cache
- **WHEN** a NASA POWER não responde, 2 dos 4 dias do intervalo estão no cache e nenhum tem estação
- **THEN** `datas_ausentes` contém só os 2 dias fora do cache

### Requirement: Parâmetros aceitos
O comando SHALL ter coordenada dentro da faixa, `inicio` a partir de 1981-01-01 (início da NASA POWER), `inicio` não depois de `fim`, no máximo 400 dias e `fim` em dia fechado, isto é, anterior ao dia corrente de Brasília. Fora disso, o motivo é `"parametros_invalidos"`.

#### Scenario: Intervalo invertido
- **WHEN** `inicio` é depois de `fim`
- **THEN** é publicado `climate.series.failed` com `motivo` `"parametros_invalidos"`

#### Scenario: Dia corrente recusado
- **WHEN** `fim` é o dia corrente de Brasília (dia ainda sem as 24 horas)
- **THEN** é publicado `climate.series.failed` com `motivo` `"parametros_invalidos"`

#### Scenario: Início anterior à cobertura
- **WHEN** `inicio` é 1980-12-31
- **THEN** é publicado `climate.series.failed` com `motivo` `"parametros_invalidos"`

### Requirement: Dia sem dado utilizável
O dia SHALL ficar ausente (e a série falha com `"clima_indisponivel"`) quando uma variável sem estação não tem valor finito da NASA POWER (falha, timeout, -999 ou fora da resposta), ou quando o dia fundido tem Tmax menor que Tmin.

#### Scenario: NASA com dia ausente
- **WHEN** a NASA POWER devolve -999 para um dia sem estação
- **THEN** é publicado `climate.series.failed` com `motivo` `"clima_indisponivel"` e as datas ausentes em `datas_ausentes`

#### Scenario: Temperaturas incoerentes
- **WHEN** um dia fundido tem Tmax menor que Tmin (a ET0 não tem raiz real)
- **THEN** é publicado `climate.series.failed` com `motivo` `"clima_indisponivel"` e o dia em `datas_ausentes`

### Requirement: Comando fora do contrato
Um comando cujo payload não passa no contrato (campo faltando ou extra, tipo errado, data fora de AAAA-MM-DD) SHALL ir à fila morta pelo consumidor base, sem `climate.series.failed`; quem espera a resposta depende do próprio timeout.

#### Scenario: Payload fora do contrato
- **WHEN** chega `climate.series.build` com `inicio` "15/10/2024"
- **THEN** a mensagem vai à fila morta `climate.commands.dlq` e nenhum `climate.series.failed` é publicado

### Requirement: Cache da NASA POWER
Respostas da NASA POWER SHALL ser reutilizadas pela coordenada exata do comando (4 casas decimais) e por dia: por 24 h para valores obtidos até 90 dias depois do dia (provisórios, a NASA ainda os revisa) e sem prazo para valores obtidos depois disso. Só entram no cache dias com os quatro parâmetros presentes.

#### Scenario: Pedido repetido
- **WHEN** dois comandos com a mesma coordenada chegam com 1 h de intervalo, para um período de 2023
- **THEN** a NASA POWER é consultada só no primeiro
