# Spec Delta

## ADDED Requirements

### Requirement: Pedido assíncrono de simulação
`POST /api/simulations` SHALL aceitar os mesmos campos, padrões, validações e mensagens 400 da simulation-api. Válido, publica `simulation.run` e responde 202 com `{"id", "status": "recebida", "eventos": "/api/simulations/<id>/events"}`.

#### Scenario: Pedido aceito
- **WHEN** o cliente envia `{"regiao": 60, "dt_i": "2024-10-15", "dt_f": "2025-03-15"}`
- **THEN** a resposta é 202 com `id` e `status` "recebida", em menos de 200 ms

#### Scenario: Região fora do catálogo
- **WHEN** `regiao` é 99
- **THEN** a resposta é 400 com `error` contendo "Região 99 não existe" e a lista de ids válidos, e nada é publicado

### Requirement: Estado da simulação
`GET /api/simulations/{id}` SHALL responder 200 com `status`, os instantes de cada transição e, quando terminada, `resultado` (corpo de sucesso da simulation-api) ou `erro` (`{"error", "motivo"}`). Para id desconhecido, 404 com `{"error": "Simulação não encontrada"}`.

#### Scenario: Simulação concluída
- **WHEN** o cliente consulta uma simulação concluída
- **THEN** a resposta traz `status` "concluida" e `resultado` com `crescimento` e `solo`

### Requirement: Acompanhamento por SSE
`GET /api/simulations/{id}/events` SHALL responder `text/event-stream`, com eventos `status`, `completed` (dados = resultado) ou `failed` (dados = `{"error", "motivo"}`) e um comentário de vida a cada 15 s. A conexão fecha após o evento final.

#### Scenario: Acompanhar até o fim
- **WHEN** o cliente abre o SSE logo após o 202
- **THEN** recebe os eventos `status` de cada transição e um `completed`, e a conexão fecha

#### Scenario: Simulação já terminada
- **WHEN** o cliente abre o SSE de uma simulação já concluída
- **THEN** recebe o evento final imediatamente e a conexão fecha

#### Scenario: Reconexão
- **WHEN** a conexão cai e o navegador reconecta enviando `Last-Event-ID`
- **THEN** só os eventos posteriores àquele id são enviados, sem repetir os anteriores
