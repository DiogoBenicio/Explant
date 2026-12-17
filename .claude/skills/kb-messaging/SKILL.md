---
name: kb-messaging
description: Mensageria do Explant (RabbitMQ, envelope, catálogo, outbox/inbox, retentativa/DLQ, logs) e armadilhas. Carregue em tarefa que publica ou consome mensagens. Regras na spec messaging-backbone.
---

# Mensageria

Fontes: `services/explant-shared/explant_shared/`, `openspec/changes/add-async-backbone/design.md` (D3–D6)

## Onde fica
- Biblioteca `explant_shared`: `envelope.py`, `contratos.py`, `topologia.py`, `publicador.py`, `outbox.py`, `relay.py`, `inbox.py`, `consumidor.py`, `limpeza.py`, `logs.py`, `comum.py` (`schema_valido`, `motivo_falha`).
- Catálogo de mensagens é código: `explant_shared.contratos` (um modelo pydantic de payload por `type`); fonte única das próximas changes. Payload incompatível cria `version` 2.

## Topologia (`topologia.py`)
- Exchanges: `explant.commands` (direct, uma fila por serviço), `explant.events` (topic, uma fila por assinante), `explant.retry` (direct), `explant.dlx` (direct).
- Filas quorum duráveis, nome `<serviço>.<assunto>` (ex.: `projector.events`); retentativa em `<fila>.retry.5s|30s|5m`, morta em `<fila>.dlq`.
- Atrasos vêm de `MENSAGERIA_RETRY_ATRASOS` (padrão `5s,30s,5m`). Reenvio publica na `explant.retry` com confirmação e só então confirma a original.

## Outbox e relay
- `<schema>.outbox` na mesma transação do efeito; o relay (`relay.py`) lê por `id` com `FOR UPDATE SKIP LOCKED`, publica com confirmação e marca `enviado_em`. Acorda por `LISTEN/NOTIFY` + varredura de 1 s.
- Publicação `mandatory`: sem rota, o FastStream 0.7.9 devolve `DeliveredMessage` sem levantar; o publicador converte em `MensagemDevolvida`.
- O relay isola linha inválida (marca e segue). Limite: um lote inteiro (100) de inválidas é relido a cada ciclo e bloqueia as seguintes.
- Contrato weather: `LOTE_MAXIMO`=500 fixo (`explant_shared/contratos.py`); produtor usa `lote_evento()` (`WEATHER_LOTE_EVENTO`, teto 500).
- Contratos climate (`climate.series.build` → `ready`/`failed`) e simulation (`run` comando; `status_changed` com `seq`, `completed`, `failed`), todos v1 em `contratos.py`; falha de negócio vira `failed`, payload fora do contrato vai à DLQ.
- Prefetch por assinante: `channel=Channel(prefetch_count=n)` (FastStream 0.7.9); `simulation.events` usa `SIMULATION_CONCORRENCIA` (2 handlers medidos).
- Republicação (`consumidor.py:~87`) copia `message_id`/`correlation_id` e descarta `x-death`/`x-first-death`/`x-last-death`.

## Inbox e idempotência
- `<schema>.inbox (message_id, consumidor)` (pk composta): o efeito e o INSERT na inbox vão na mesma transação; conflito = duplicata, confirma sem efeito. Loga `publicada` após a confirmação.
- O `Consumidor` mantém a conexão do banco (transação da inbox) presa durante o handler; handler lento (AquaCrop) ocupa o pool (5+10 padrão): prefetch alto exige `pool_size` maior.
- `limpeza.py`: job diário apaga inbox e outbox enviada com mais de 7 dias.

## Logs
- structlog JSON (`logs.py`: `configurar_logs`, `contexto_mensagem`) com `correlation_id` do envelope. Seguir um pedido: `docker compose logs <serviços> | grep <X-Correlation-ID>`.

## Armadilhas e bordas
- Ordem entre mensagens não é garantida (relay, retentativa): consumidor não pode depender dela.
- A inbox é por schema e por consumidor: o mesmo `message_id` em dois consumidores não colide.
- Ordem de subida do consumidor: `broker.connect()` → `declarar_topologia` → `broker.start()` (`consumidor.py:102-106`); declarar antes de conectar ou iniciar sem declarar quebra.
- Chaves de roteamento de teste usam o prefixo `teste.`: com `pipeline.*` os testes encheram `projector.events.dlq` (128 msgs) via projector real.
- Risco: broker fora → mensagens ficam na outbox (zero perda, `services/scripts/teste-resiliencia.sh`); o gateway fica `unhealthy` e volta sozinho.
- Testes e execução: `kb-services`.
