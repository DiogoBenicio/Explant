from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.retencao import descartar_particoes_vencidas, executar_retencao

pytestmark = pytest.mark.integracao

OBS = text("INSERT INTO clima.observacao (fonte, codigo, hora_utc, chuva_mm, hash) VALUES ('alertario','1',:h,1.0,'a')")


async def _hora(sm, dias_atras: int) -> datetime:
    h = (datetime.now(timezone.utc) - timedelta(days=dias_atras)).replace(minute=0, second=0, microsecond=0)
    async with sm.begin() as s:
        await s.execute(text("SELECT clima.criar_particao(CAST(:d AS date))"), {"d": h.date()})
        await s.execute(OBS, {"h": h})
    return h


async def _horas(sm) -> list[datetime]:
    async with sm() as s:
        return [r[0] for r in (await s.execute(text("SELECT hora_utc FROM clima.observacao ORDER BY 1"))).all()]


async def test_dado_vencido_removido_sem_afetar_o_recente(sm):
    velha = await _hora(sm, 800)
    recente = await _hora(sm, 1)
    assert await _horas(sm) == [velha, recente]
    r = await executar_retencao(sm, dias=730)
    assert await _horas(sm) == [recente]
    assert len(r["particoes_descartadas"]) == 1


async def test_particao_do_mes_corrente_e_futuras_nunca_caem(sm):
    r = await executar_retencao(sm, dias=0)
    # com retenção 0 só caem meses já encerrados; o corrente e os 2 seguintes ficam
    assert r["particoes_descartadas"] == []
    async with sm() as s:
        n = (await s.execute(text("SELECT count(*) FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid WHERE c.relkind='r'"))).scalar_one()
    assert n == 3


async def test_retencao_idempotente(sm):
    await _hora(sm, 800)
    assert len(await descartar_particoes_vencidas(sm, 730)) == 1
    assert await descartar_particoes_vencidas(sm, 730) == []


async def test_limpa_auxiliares(sm):
    async with sm.begin() as s:
        await s.execute(text(
            "INSERT INTO clima.leitura_bruta_aux (fonte, codigo, instante, chave, valores, recebido_em) VALUES "
            "('a','1',now(),'x','{}', now() - interval '49 hours'), ('a','2',now(),'x','{}', now() - interval '47 hours')"))
        await s.execute(text(
            "INSERT INTO clima.coleta_execucao (fonte, inicio) VALUES ('a', now() - interval '731 days'), ('a', now() - interval '729 days')"))
    r = await executar_retencao(sm, dias=730)
    assert (r["leitura_bruta_aux"], r["coleta_execucao"]) == (1, 1)
    async with sm() as s:
        assert (await s.execute(text("SELECT count(*) FROM clima.leitura_bruta_aux"))).scalar_one() == 1
        assert (await s.execute(text("SELECT count(*) FROM clima.coleta_execucao"))).scalar_one() == 1
