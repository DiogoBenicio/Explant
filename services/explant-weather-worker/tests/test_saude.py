"""Saúde: envelope `weather.source.health` e heartbeat só com banco e broker ok."""
import asyncio
from datetime import datetime, timezone

from app import saude
from explant_shared.contratos import ExecucaoFonte, validar

T = datetime(2026, 12, 14, 20, tzinfo=timezone.utc)


def test_envelope_valida_no_catalogo():
    exe = ExecucaoFonte(inicio=T, fim=T, requisicoes=1, gravadas=2, erros=0)
    env = saude.envelope_saude("alertario", "Alerta Rio", True, "ok", T, exe, "cid-1")
    envelope, payload = validar(env.para_json())
    assert envelope.type == "weather.source.health" and envelope.correlation_id == "cid-1"
    assert (payload.status, payload.execucao.gravadas) == ("ok", 2)


def test_envelope_desabilitada_sem_execucao():
    _, payload = validar(saude.envelope_saude("alertario", "Alerta Rio", False, "desabilitada", None, None).para_json())
    assert (payload.habilitada, payload.execucao) == (False, None)


async def _rodar_heartbeat(caminho, banco, mensageria):
    async def _b(_):
        return banco

    async def _m(_):
        return mensageria
    original = saude.banco_ok, saude.broker_ok
    saude.banco_ok, saude.broker_ok = _b, _m
    try:
        tarefa = asyncio.create_task(saude.heartbeat(caminho, None, None, intervalo=0.05))
        await asyncio.sleep(0.2)
        tarefa.cancel()
    finally:
        saude.banco_ok, saude.broker_ok = original


async def test_heartbeat_so_com_banco_e_broker_ok(tmp_path):
    for banco, broker, toca in [(True, True, True), (False, True, False), (True, False, False)]:
        arq = tmp_path / f"hb-{banco}-{broker}"
        await _rodar_heartbeat(arq, banco, broker)
        assert arq.exists() is toca
