# messaging-backbone Specification

## Purpose

Garante a troca de mensagens entre os microserviços do Explant: formato único, separação entre comandos e eventos, publicação sem perda, consumo sem efeito duplicado e tratamento de falhas.

## Requirements

### Requirement: Envelope versionado
Toda mensagem SHALL ser JSON com `message_id` (UUID), `type`, `version` (inteiro ≥ 1), `occurred_at` (UTC, ISO-8601), `producer`, `correlation_id`, `causation_id` (opcional) e `payload`. O `type` pertence ao catálogo de tipos da iniciativa.

#### Scenario: Mensagem válida
- **WHEN** um serviço publica `pipeline.ping` com todos os campos do envelope
- **THEN** o consumidor a aceita e processa

#### Scenario: Mensagem malformada
- **WHEN** chega uma mensagem sem `message_id` ou com `type` fora do catálogo
- **THEN** ela vai direto para a fila morta, sem retentativa, com o motivo registrado

### Requirement: Comandos e eventos
Comandos SHALL ser entregues a um único consumidor do serviço destino; eventos SHALL ser entregues a cada serviço assinante. A chave de roteamento é o `type`.

#### Scenario: Evento com dois assinantes
- **WHEN** um evento tem dois serviços assinantes
- **THEN** cada serviço recebe uma cópia

#### Scenario: Comando com réplicas
- **WHEN** um comando é publicado e o serviço destino tem duas réplicas
- **THEN** só uma réplica o recebe

### Requirement: Publicação garantida
O serviço que altera seu estado e publica uma mensagem SHALL gravar as duas coisas na mesma transação. A mensagem só é marcada como enviada depois da confirmação do broker.

#### Scenario: Broker fora
- **WHEN** o broker fica parado por 30 s enquanto um serviço publica
- **THEN** todas as mensagens são entregues depois que o broker volta, sem perda

#### Scenario: Falha antes do commit
- **WHEN** a transação do serviço falha
- **THEN** nenhuma mensagem dela é publicada

### Requirement: Consumo idempotente
O consumidor SHALL registrar o `message_id` processado na mesma transação do seu efeito. Uma reentrega da mesma mensagem não repete o efeito.

#### Scenario: Mensagem entregue duas vezes
- **WHEN** o broker entrega a mesma mensagem duas vezes
- **THEN** o efeito acontece uma única vez

### Requirement: Retentativa e fila morta
Uma falha transitória no consumo SHALL ser re-tentada após 5 s, 30 s e 5 min. Esgotadas as tentativas, a mensagem vai para a fila morta da fila de origem com o motivo da falha.

#### Scenario: Falha transitória
- **WHEN** o banco do consumidor fica fora por 10 s
- **THEN** a mensagem é processada numa retentativa

#### Scenario: Falha permanente
- **WHEN** o processamento falha nas 3 retentativas
- **THEN** a mensagem fica na fila morta com o motivo e não bloqueia as seguintes

### Requirement: Rastreabilidade
Cada serviço SHALL registrar logs em JSON com `message_id`, `type` e `correlation_id` de toda mensagem publicada ou consumida, sem credenciais nem payload sensível.

#### Scenario: Seguir um pedido
- **WHEN** os logs são filtrados por um `correlation_id`
- **THEN** aparecem a publicação e o consumo de todas as mensagens daquele fluxo
