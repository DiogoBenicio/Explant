"""Topologia do RabbitMQ (design D3), declarada de forma idempotente.

Exchanges: explant.commands (direct), explant.events (topic), explant.retry (direct)
e explant.dlx (direct). Para cada fila `<servico>.<assunto>`:
- fila principal quorum durável, com x-delivery-limit explícito e dead-letter para a dlq;
- `<fila>.retry.<atraso>` com TTL, que devolve a mensagem à fila de origem;
- `<fila>.dlq` ligada à explant.dlx.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from faststream.rabbit import RabbitExchange
from faststream.rabbit.schemas import Channel
from faststream.rabbit.schemas.exchange import ExchangeType

EXCHANGE_COMMANDS = "explant.commands"
EXCHANGE_EVENTS = "explant.events"
EXCHANGE_RETRY = "explant.retry"
EXCHANGE_DLX = "explant.dlx"

ATRASOS_PADRAO = "5s,30s,5m"
DELIVERY_LIMIT = 10
PREFETCH = 10

_UNIDADES_MS = {"ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000}
_ATRASO_RE = re.compile(r"^(\d+)(ms|s|m|h)$")


def canal_padrao() -> Channel:
    """Canal do broker com prefetch 10 e publisher confirms (para `RabbitBroker(default_channel=...)`)."""
    return Channel(prefetch_count=PREFETCH, publisher_confirms=True)


def parse_atrasos(texto: str | None = None) -> list[tuple[str, int]]:
    """'5s,30s,5m' -> [('5s', 5000), ('30s', 30000), ('5m', 300000)].

    Sem argumento, lê MENSAGERIA_RETRY_ATRASOS (padrão 5s,30s,5m). Rótulos repetidos são rejeitados,
    pois dão o nome da fila de retentativa.
    """
    if texto is None:
        texto = os.environ.get("MENSAGERIA_RETRY_ATRASOS") or ATRASOS_PADRAO
    saida: list[tuple[str, int]] = []
    for parte in texto.split(","):
        rotulo = parte.strip().lower()
        m = _ATRASO_RE.match(rotulo)
        if not m or int(m.group(1)) <= 0:
            raise ValueError(f"atraso inválido em MENSAGERIA_RETRY_ATRASOS: {parte!r}")
        saida.append((rotulo, int(m.group(1)) * _UNIDADES_MS[m.group(2)]))
    if len({r for r, _ in saida}) != len(saida):
        raise ValueError("atrasos repetidos em MENSAGERIA_RETRY_ATRASOS")
    return saida


@dataclass(frozen=True)
class Fila:
    """Fila de um serviço: nome `<servico>.<assunto>`, exchange de origem e chaves de ligação.

    Comando: exchange="commands", chaves = types do comando. Evento: exchange="events",
    chaves = padrões topic (ex.: "weather.#", "simulation.*").
    """

    nome: str
    exchange: str  # "commands" | "events"
    chaves: tuple[str, ...] = field(default_factory=tuple)
    atrasos: tuple[tuple[str, int], ...] = field(default_factory=lambda: tuple(parse_atrasos()))

    def __post_init__(self) -> None:
        if self.exchange not in ("commands", "events"):
            raise ValueError("exchange deve ser 'commands' ou 'events'")

    @property
    def dlq(self) -> str:
        return f"{self.nome}.dlq"

    def fila_retry(self, rotulo: str) -> str:
        return f"{self.nome}.retry.{rotulo}"

    @property
    def nome_exchange(self) -> str:
        return EXCHANGE_COMMANDS if self.exchange == "commands" else EXCHANGE_EVENTS


def exchanges() -> dict[str, RabbitExchange]:
    return {
        EXCHANGE_COMMANDS: RabbitExchange(EXCHANGE_COMMANDS, type=ExchangeType.DIRECT, durable=True),
        EXCHANGE_EVENTS: RabbitExchange(EXCHANGE_EVENTS, type=ExchangeType.TOPIC, durable=True),
        EXCHANGE_RETRY: RabbitExchange(EXCHANGE_RETRY, type=ExchangeType.DIRECT, durable=True),
        EXCHANGE_DLX: RabbitExchange(EXCHANGE_DLX, type=ExchangeType.DIRECT, durable=True),
    }


def argumentos_principal(fila: Fila) -> dict[str, Any]:
    return {
        "x-queue-type": "quorum",
        "x-delivery-limit": DELIVERY_LIMIT,
        "x-dead-letter-exchange": EXCHANGE_DLX,
        "x-dead-letter-routing-key": fila.dlq,
    }


def argumentos_retry(fila: Fila, ttl_ms: int) -> dict[str, Any]:
    # exchange padrão ("") + routing key = nome da fila devolve a mensagem à origem
    return {
        "x-queue-type": "quorum",
        "x-message-ttl": ttl_ms,
        "x-dead-letter-exchange": "",
        "x-dead-letter-routing-key": fila.nome,
    }


def argumentos_dlq() -> dict[str, Any]:
    return {"x-queue-type": "quorum"}


async def declarar_topologia(broker: Any, *filas: Fila) -> None:
    """Declara exchanges, filas e ligações. Idempotente; o broker precisa estar conectado.

    Chame depois de `await broker.connect()` e antes de `await broker.start()`.
    """
    from faststream.rabbit import RabbitQueue
    from faststream.rabbit.schemas.queue import QueueType

    trocas = {nome: await broker.declare_exchange(ex) for nome, ex in exchanges().items()}
    for fila in filas:
        q = await broker.declare_queue(
            RabbitQueue(fila.dlq, queue_type=QueueType.QUORUM, durable=True, arguments=argumentos_dlq())
        )
        await q.bind(trocas[EXCHANGE_DLX], routing_key=fila.dlq)
        for rotulo, ttl in fila.atrasos:
            nome = fila.fila_retry(rotulo)
            q = await broker.declare_queue(
                RabbitQueue(nome, queue_type=QueueType.QUORUM, durable=True, arguments=argumentos_retry(fila, ttl))
            )
            await q.bind(trocas[EXCHANGE_RETRY], routing_key=nome)
        q = await broker.declare_queue(
            RabbitQueue(fila.nome, queue_type=QueueType.QUORUM, durable=True, arguments=argumentos_principal(fila))
        )
        for chave in fila.chaves:
            await q.bind(trocas[fila.nome_exchange], routing_key=chave)
