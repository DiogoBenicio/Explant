import json

import pytest

from explant_shared import Envelope


class SessaoFalsa:
    """Registra o que `gravar_na_outbox` executa, sem banco."""

    def __init__(self):
        self.chamadas = []

    async def execute(self, stmt, params=None):
        self.chamadas.append((str(stmt), params or {}))

    def respostas(self) -> list[tuple[str, Envelope]]:
        """(routing_key, envelope) de cada INSERT na outbox."""
        return [(p["rk"], Envelope.de_json(p["env"])) for sql, p in self.chamadas if "INSERT INTO climate.outbox" in sql]


@pytest.fixture
def sessao():
    return SessaoFalsa()


def comando(**kw) -> Envelope:
    d = {"latitude": -40.0, "longitude": -30.0, "inicio": "2024-10-15", "fim": "2025-03-15"}
    d.update(kw)
    return Envelope.criar("climate.series.build", d, "teste")
