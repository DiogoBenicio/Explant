# api-gateway Specification

## Purpose

Define o gateway como único serviço HTTP de negócio do Explant assíncrono: ele recebe pedidos, publica comandos, lê projeções e responde com formato de erro previsível.

## Requirements

### Requirement: Saúde do gateway
`GET /api/health` SHALL responder 200 com `{"status": "ok", "dependencias": {"broker": "ok", "database": "ok"}}`. Se uma dependência estiver fora, responde 503 e marca a dependência como `"indisponivel"`.

#### Scenario: Tudo saudável
- **WHEN** broker e banco estão no ar
- **THEN** a resposta é 200 com as duas dependências `"ok"`

#### Scenario: Broker fora
- **WHEN** o broker está parado
- **THEN** a resposta é 503 com `"broker": "indisponivel"`

### Requirement: Verificação ponta a ponta
`POST /api/health/pipeline` SHALL publicar um `pipeline.ping` e aguardar até 10 s pela projeção. Com sucesso, responde 200 com `{"status": "ok", "atraso_ms": <n>}`; sem confirmação, 504 com `{"error": "Projeção não confirmou em 10 s"}`.

#### Scenario: Caminho íntegro
- **WHEN** todos os serviços estão saudáveis
- **THEN** a resposta é 200 com `atraso_ms` abaixo de 5000

#### Scenario: Projeção parada
- **WHEN** o serviço de projeção está parado
- **THEN** a resposta é 504 com o erro de projeção não confirmada

#### Scenario: Abuso do ping
- **WHEN** um cliente envia `POST /api/health/pipeline` acima de `EXPLANT_RATE_LIMIT_POR_MIN` (com rajada de 20)
- **THEN** as requisições excedentes recebem 429 da borda sem chegar ao gateway, e nenhuma linha nova é gravada na outbox por elas

### Requirement: Formato de erro do gateway
Toda resposta de erro do gateway SHALL ser JSON `{"error": <mensagem>}` em pt-BR, sem stack trace, SQL ou nomes internos.

#### Scenario: Rota inexistente
- **WHEN** o cliente chama `GET /api/nao-existe`
- **THEN** a resposta é 404 com `{"error": "Rota não encontrada"}`

#### Scenario: Falha inesperada
- **WHEN** ocorre uma exceção não tratada no gateway
- **THEN** a resposta é 500 com `{"error": "Erro interno do servidor"}` e o detalhe fica só no log
