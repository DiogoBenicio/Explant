# Spec Delta

## Purpose

Expõe por HTTP as fontes, estações e observações horárias coletadas, a partir do modelo de leitura, com validação e paginação previsíveis.

## ADDED Requirements

### Requirement: Listar fontes
`GET /api/sources` SHALL responder 200 com a lista de fontes, cada uma com `id`, `nome`, `habilitada`, `status` (`ok`, `degradada`, `falha`, `sem_credencial`) e `ultimo_sucesso` (UTC ISO-8601 ou nulo).

#### Scenario: Fonte sem credencial
- **WHEN** a fonte CEMADEN está sem credencial
- **THEN** ela aparece com `status: "sem_credencial"` e `ultimo_sucesso` nulo

### Requirement: Listar estações
`GET /api/stations` SHALL aceitar `fonte`, `uf`, `limit` (1 a 500, padrão 100) e `offset` (≥ 0). Responde `{"total", "itens"}`, cada item com fonte, codigo, nome, lat, lon (graus decimais), uf e `ultima_hora`.

#### Scenario: Filtro por UF
- **WHEN** o cliente pede `GET /api/stations?uf=RJ&limit=10`
- **THEN** a resposta traz no máximo 10 estações, todas com `uf` "RJ", e o `total` de estações do RJ

#### Scenario: Limite inválido
- **WHEN** o cliente pede `limit=1000`
- **THEN** a resposta é 400 com `{"error": "limit deve estar entre 1 e 500"}`

### Requirement: Estações próximas
`GET /api/stations/nearest` SHALL exigir `lat` (-90 a 90) e `lon` (-180 a 180) e aceitar `raio_km` (até 200, padrão 30) e `limit` (até 50, padrão 10). Responde as estações dentro do raio, da mais próxima para a mais distante, com `distancia_km`.

#### Scenario: Ponto no Rio de Janeiro
- **WHEN** o cliente pede `lat=-22.91&lon=-43.17&raio_km=10`
- **THEN** as estações vêm ordenadas por `distancia_km` crescente, todas com até 10 km

#### Scenario: Nenhuma estação no raio
- **WHEN** não há estação dentro do raio
- **THEN** a resposta é 200 com `itens` vazio

#### Scenario: Coordenada inválida
- **WHEN** o cliente envia `lat=95`
- **THEN** a resposta é 400 com `{"error": "lat deve estar entre -90 e 90"}`

### Requirement: Série horária de uma estação
`GET /api/observations` SHALL exigir `fonte`, `estacao`, `inicio` e `fim` (UTC ISO-8601, `fim` depois de `inicio`, intervalo de até 31 dias). Responde as horas em ordem crescente com as variáveis do modelo canônico e suas unidades nos nomes dos campos.

#### Scenario: Série de um dia
- **WHEN** o cliente pede 24 h de uma estação que tem dados em todas as horas
- **THEN** a resposta traz 24 itens ordenados por `hora_utc`

#### Scenario: Intervalo longo demais
- **WHEN** o intervalo pedido é de 40 dias
- **THEN** a resposta é 400 com `{"error": "Intervalo máximo de 31 dias"}`

#### Scenario: Estação inexistente
- **WHEN** a estação não existe na fonte informada
- **THEN** a resposta é 404 com `{"error": "Estação não encontrada"}`

### Requirement: Últimas observações
`GET /api/observations/latest` SHALL responder a observação mais recente de cada estação, filtrável por `fonte`, `uf` ou por `lat`, `lon` e `raio_km` (mesmas regras de estações próximas), com no máximo 500 itens.

#### Scenario: Últimas do RJ
- **WHEN** o cliente pede `GET /api/observations/latest?uf=RJ`
- **THEN** cada estação do RJ aparece uma vez, com a sua hora mais recente

### Requirement: Atualidade declarada
Toda resposta de sucesso das rotas de clima SHALL incluir `atualizado_em`: o instante UTC da última projeção aplicada.

#### Scenario: Projeção parada
- **WHEN** o projector está parado há 1 h e o cliente consulta
- **THEN** a resposta é atendida, e `atualizado_em` mostra o instante de 1 h atrás

### Requirement: Tempo de resposta
A série de 31 dias de uma estação SHALL responder em até 300 ms no p95, com 12 meses de dados projetados de todas as fontes.

#### Scenario: Medição local
- **WHEN** 100 consultas de 31 dias de estações diferentes são feitas em sequência
- **THEN** o p95 do tempo de resposta fica em até 300 ms
