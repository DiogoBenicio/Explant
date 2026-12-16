"""Saúde: mensagem `weather.source.health` (D10) e heartbeat do serviço (só com banco e broker ok)."""
from __future__ import annotations

import asyncio
import pathlib
from datetime import datetime

from sqlalchemy import text

from explant_shared.contratos import ExecucaoFonte, PayloadSaudeFonte
from explant_shared.envelope import Envelope

PRODUCER = "explant-weather-worker"
TIPO_SAUDE = "weather.source.health"


def envelope_saude(
    fonte: str,
    nome: str,
    habilitada: bool,
    status: str,
    ultimo_sucesso: datetime | None,
    execucao: ExecucaoFonte | None,
    correlation_id: str | None = None,
) -> Envelope:
    payload = PayloadSaudeFonte(
        fonte=fonte, nome=nome, habilitada=habilitada, status=status,
        ultimo_sucesso=ultimo_sucesso, execucao=execucao,
    )
    return Envelope.criar(TIPO_SAUDE, payload.model_dump(mode="json"), PRODUCER, correlation_id=correlation_id)


async def banco_ok(engine) -> bool:
    try:
        async def _q():
            async with engine.connect() as con:
                await con.execute(text("SELECT 1"))
        await asyncio.wait_for(_q(), timeout=2)
        return True
    except Exception:
        return False


async def broker_ok(broker) -> bool:
    try:
        return bool(await asyncio.wait_for(broker.ping(timeout=2), timeout=3))
    except Exception:
        return False


async def heartbeat(caminho: pathlib.Path, engine, broker, intervalo: float = 10.0) -> None:
    """Só toca o arquivo quando banco e broker respondem; senão o healthcheck expira."""
    while True:
        banco, mensageria = await asyncio.gather(banco_ok(engine), broker_ok(broker))
        if banco and mensageria:
            caminho.touch()
        await asyncio.sleep(intervalo)
