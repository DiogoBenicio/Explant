"""Publicação no RabbitMQ via FastStream, com publisher confirms e `mandatory`."""
from __future__ import annotations

import asyncio
from typing import Any

from aiormq.abc import DeliveredMessage
from faststream.rabbit import ExchangeType, RabbitBroker, RabbitExchange

from explant_shared.envelope import Envelope

_TIPOS = {
    "explant.events": ExchangeType.TOPIC,
    "explant.commands": ExchangeType.DIRECT,
    "explant.retry": ExchangeType.DIRECT,
    "explant.dlx": ExchangeType.DIRECT,
}


class MensagemDevolvida(Exception):
    """O broker não conseguiu rotear a mensagem (`mandatory`): nenhuma fila ligada à chave."""


def verificar_devolucao(resultado: Any, exchange: str, routing_key: str) -> None:
    """Com `mandatory=True` e sem rota, o aio-pika devolve a mensagem (`DeliveredMessage`) em vez do ack."""
    if isinstance(resultado, DeliveredMessage):
        raise MensagemDevolvida(f"sem rota em {exchange} para {routing_key}")


def exchange_referencia(nome: str) -> RabbitExchange:
    """Referência (sem declarar) a uma exchange criada pela topologia."""
    return RabbitExchange(nome, type=_TIPOS.get(nome, ExchangeType.DIRECT), durable=True, declare=False)


async def publicar_confirmado(
    broker: Any, corpo: bytes, exchange: str, routing_key: str, timeout: float = 5.0, **kw: Any
) -> None:
    """Publica com confirmação e `mandatory=True`; levanta `MensagemDevolvida` se não houver rota."""
    resultado = await asyncio.wait_for(
        broker.publish(
            corpo, exchange=exchange_referencia(exchange), routing_key=routing_key,
            mandatory=True, persist=True, **kw,
        ),
        timeout=timeout,
    )
    verificar_devolucao(resultado, exchange, routing_key)


class Publicador:
    """Publica envelopes; só retorna depois da confirmação do broker.

    Levanta exceção se o broker estiver fora, não confirmar ou não houver fila ligada
    à chave (`MensagemDevolvida`). As exchanges são criadas pela topologia, aqui só
    são referenciadas (`declare=False`).
    """

    def __init__(self, broker: RabbitBroker, timeout: float = 5.0):
        self._broker = broker
        self._timeout = timeout

    async def publicar(self, envelope: Envelope, exchange: str, routing_key: str) -> None:
        await publicar_confirmado(
            self._broker,
            envelope.para_json().encode(),
            exchange,
            routing_key,
            timeout=self._timeout,
            message_id=str(envelope.message_id),
            correlation_id=envelope.correlation_id,
            content_type="application/json",
        )
