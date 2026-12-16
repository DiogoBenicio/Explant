from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from app.migracao import migrar

pytestmark = pytest.mark.integracao


def _meses_a_frente(n: int) -> list[str]:
    hoje = datetime.now(timezone.utc)
    return [f"observacao_p{(hoje.year * 12 + hoje.month - 1 + i) // 12}{(hoje.year * 12 + hoje.month - 1 + i) % 12 + 1:02d}" for i in range(n + 1)]


async def _nomes(con, sql):
    return {r[0] for r in (await con.execute(text(sql))).all()}


async def test_tabelas_e_particoes(engine):
    async with engine.connect() as con:
        tabelas = await _nomes(con, "SELECT table_name FROM information_schema.tables WHERE table_schema='clima'")
        particoes = await _nomes(con, "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid WHERE c.relkind='r'")
    for t in ("fonte", "estacao", "observacao", "leitura_bruta_aux", "coleta_execucao", "fonte_estado", "outbox", "alembic_version"):
        assert t in tabelas
    assert particoes == set(_meses_a_frente(2))


async def test_migrar_duas_vezes_e_idempotente(engine):
    await migrar(engine)


async def test_insercao_e_conflito_na_particao(engine):
    agora = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    ins = text("INSERT INTO clima.observacao (fonte, codigo, hora_utc, chuva_mm, hash) VALUES ('alertario','1',:h,1.0,'a')")
    async with engine.begin() as con:
        await con.execute(ins, {"h": agora})
    with pytest.raises(Exception):
        async with engine.begin() as con:
            await con.execute(ins, {"h": agora})


async def test_outbox_com_colunas_do_relay(engine):
    async with engine.connect() as con:
        cols = await _nomes(con, "SELECT column_name FROM information_schema.columns WHERE table_schema='clima' AND table_name='outbox'")
    assert {"id", "envelope", "exchange", "routing_key", "enviado_em", "tentativas"} <= cols


async def test_leitura_bruta_unica_por_fonte_codigo_instante_chave(engine):
    ins = text("INSERT INTO clima.leitura_bruta_aux (fonte, codigo, instante, chave, valores) "
               "VALUES ('a','1','2026-12-01T10:15:00Z',:c,'{}')")
    async with engine.begin() as con:
        await con.execute(ins, {"c": "acum:chuva_mm"})
        await con.execute(ins, {"c": "inst:temperatura_c"})      # outra chave, mesmo instante
    with pytest.raises(Exception):
        async with engine.begin() as con:
            await con.execute(ins, {"c": "acum:chuva_mm"})
