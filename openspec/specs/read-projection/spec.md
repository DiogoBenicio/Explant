# read-projection Specification

## Purpose

Define o banco principal como modelo de leitura (CQRS): ele é escrito só a partir de eventos e lido pelo gateway, com atraso medido.

## Requirements

### Requirement: Projeção escrita só por eventos
O schema de leitura do banco principal SHALL ser escrito apenas pelo serviço de projeção, a partir de eventos. Os demais serviços só leem.

#### Scenario: Escrita indevida
- **WHEN** o papel do gateway tenta inserir no schema de leitura
- **THEN** o banco nega a operação por falta de permissão

### Requirement: Projeção do evento de teste
Cada evento `pipeline.ping` SHALL gerar um registro de leitura com `message_id`, `occurred_at` e o instante em que foi projetado.

#### Scenario: Ping projetado
- **WHEN** um `pipeline.ping` é publicado
- **THEN** o registro correspondente aparece no schema de leitura

### Requirement: Atraso da projeção
A projeção SHALL registrar o atraso de cada evento (instante projetado − `occurred_at`). Em operação normal, ele fica em até 5 s.

#### Scenario: Operação normal
- **WHEN** 100 eventos de teste são publicados com todos os serviços saudáveis
- **THEN** o atraso registrado de cada um é de até 5 s
