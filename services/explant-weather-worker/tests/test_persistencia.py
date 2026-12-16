from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.fontes.base import EstacaoBruta, LeituraBruta
from app.persistencia import gravar_coleta
from explant_shared.contratos import lote_evento

pytestmark = pytest.mark.integracao

H0 = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)      # hora 10:00; leituras com fim em (10:00, 11:00]
AGORA = datetime(2026, 12, 1, 10, 30, tzinfo=timezone.utc)


def _est(codigo="1", **kw):
    return EstacaoBruta(codigo=codigo, nome=f"Est {codigo}", lat=-22.9, lon=-43.2, tipo="pluviometrica", **kw)


def _lei(codigo="1", hora=H0, chuva=1.0, minuto=15, acum=True, **extra):
    """Leitura com fim `hora + minuto` (cai na hora `hora`)."""
    valores = {"chuva_mm": chuva, **extra} if chuva is not None else dict(extra)
    return LeituraBruta(codigo, hora + timedelta(minutes=minuto), valores, acumulado_60min=acum)


def _met(codigo="1", hora=H0, minuto=15, **valores):
    return LeituraBruta(codigo, hora + timedelta(minutes=minuto), valores)


async def _grav(sm, leituras, estacoes=(), agora=AGORA, **kw):
    return await gravar_coleta(sm, "alertario", list(estacoes), list(leituras), agora, **kw)


async def _obs(sm):
    async with sm() as s:
        return (await s.execute(text(
            "SELECT codigo, hora_utc, chuva_mm, temperatura_c, umidade_pct, pressao_hpa, qualidade, completa "
            "FROM clima.observacao ORDER BY codigo, hora_utc"))).all()


async def _brutas(sm):
    async with sm() as s:
        return (await s.execute(text("SELECT count(*) FROM clima.leitura_bruta_aux"))).scalar_one()


async def _outbox(sm):
    async with sm() as s:
        rows = (await s.execute(text("SELECT routing_key, envelope FROM clima.outbox ORDER BY id"))).all()
    return [(r[0], r[1]) for r in rows]


async def test_coleta_repetida_nao_duplica(sm):
    r1 = await _grav(sm, [_lei()], [_est()])
    r2 = await _grav(sm, [_lei()], [_est()])
    assert (r1.estacoes_novas, r1.gravadas, r1.publicadas) == (1, 1, 1)
    assert (r2.estacoes_novas, r2.gravadas, r2.publicadas) == (0, 0, 0)
    async with sm() as s:
        assert (await s.execute(text("SELECT count(*) FROM clima.observacao"))).scalar_one() == 1
    assert await _brutas(sm) == 1                                  # a bruta repetida cai na mesma chave
    assert [rk for rk, _ in await _outbox(sm)] == ["weather.station.discovered", "weather.observation.collected"]


async def test_dado_atrasado_cria_particao_e_grava(sm):
    velha = datetime(2024, 3, 5, 12, tzinfo=timezone.utc)
    r = await _grav(sm, [_lei(hora=velha)], agora=velha + timedelta(hours=2))
    assert r.gravadas == 1
    async with sm() as s:
        assert (await s.execute(text("SELECT to_regclass('clima.observacao_p202403') IS NOT NULL"))).scalar_one()
        assert (await s.execute(text("SELECT hora_utc FROM clima.observacao"))).scalar_one() == velha


async def test_nada_mudou_so_publica_o_que_mudou(sm):
    await _grav(sm, [_lei("1"), _lei("2")], [_est()])
    antes = len(await _outbox(sm))
    r = await _grav(sm, [_lei("1"), _lei("2", chuva=5.0, minuto=20)], [_est()])
    assert (r.gravadas, r.publicadas) == (1, 1)
    saidas = await _outbox(sm)
    assert len(saidas) == antes + 1
    obs = saidas[-1][1]["payload"]["observacoes"]
    assert [(o["codigo"], o["chuva_mm"]) for o in obs] == [("2", 5.0)]


async def test_estacao_nova_antes_das_observacoes(sm):
    await _grav(sm, [_lei("1"), _lei("2")], [_est("1"), _est("2")])
    tipos = [rk for rk, _ in await _outbox(sm)]
    assert tipos == ["weather.station.discovered"] * 2 + ["weather.observation.collected"]
    saidas = await _outbox(sm)
    assert {e["payload"]["codigo"] for _, e in saidas[:2]} == {"1", "2"}
    assert all(e["producer"] == "explant-weather-worker" for _, e in saidas)


async def test_estacao_com_metadados_alterados_e_republicada(sm):
    r1 = await _grav(sm, [], [_est(metadados={"bacia": "A"})])
    r2 = await _grav(sm, [], [_est(metadados={"bacia": "A"})])          # igual: nada
    r3 = await _grav(sm, [], [_est(metadados={"bacia": "B"})])          # metadados mudaram
    r4 = await _grav(sm, [], [_est(metadados={"bacia": "B"})])
    assert [r.estacoes_novas for r in (r1, r2, r3, r4)] == [1, 0, 0, 0]      # só a 1ª é "nova"
    saidas = await _outbox(sm)
    assert [rk for rk, _ in saidas] == ["weather.station.discovered"] * 2
    assert [e["payload"]["metadados"] for _, e in saidas] == [{"bacia": "A"}, {"bacia": "B"}]


async def test_hora_fechando_republica_com_completa_true(sm):
    await _grav(sm, [_lei(minuto=45)], [_est()], agora=H0 + timedelta(minutes=50))
    r = await _grav(sm, [_lei(minuto=60)], [_est()], agora=H0 + timedelta(hours=1, minutes=5))
    assert r.publicadas == 1
    ultima = (await _outbox(sm))[-1][1]["payload"]["observacoes"][0]
    assert ultima["completa"] is True


async def test_lote_acima_do_limite_e_dividido(sm):
    lote = lote_evento()
    n = lote + 5
    leituras = [_lei("1", hora=H0 - timedelta(hours=i)) for i in range(n)]
    r = await _grav(sm, leituras, correlation_id="corr-1")
    assert r.publicadas == n
    saidas = await _outbox(sm)
    assert [len(e["payload"]["observacoes"]) for _, e in saidas] == [lote, 5]
    assert all(e["correlation_id"] == "corr-1" for _, e in saidas)


async def test_rollback_nao_deixa_outbox(sm):
    # chave de partição inexistente não existe mais (criamos sob demanda): força o erro por NUL em texto
    ruim = LeituraBruta("1\x00", H0 + timedelta(minutes=15), {"chuva_mm": 1.0}, True)
    with pytest.raises(Exception):
        await _grav(sm, [_lei(), ruim], [_est()])
    assert await _outbox(sm) == []
    assert await _brutas(sm) == 0


# ---- agregação sobre as leituras brutas da hora (D4/D6) -----------------------------------------------------

async def test_variavel_ausente_no_snapshot_novo_nao_apaga_a_hora(sm):
    await _grav(sm, [_met(temperatura_c=20.0, umidade_pct=80.0, pressao_hpa=1010.0)])
    # snapshot seguinte da mesma hora sem pressão/umidade ("None" na origem): a hora mantém os valores
    await _grav(sm, [_met(minuto=30, temperatura_c=22.0)])
    [(_, _, _, temp, umid, pres, qual, _)] = await _obs(sm)
    assert (temp, umid, pres, qual) == (21.0, 80.0, 1010.0, "ok")      # temperatura vira média da hora


async def test_media_da_hora_e_soma_sobre_todas_as_brutas(sm):
    await _grav(sm, [_met(minuto=15, temperatura_c=10.0)])
    await _grav(sm, [_met(minuto=30, temperatura_c=20.0), _met(minuto=45, temperatura_c=30.0)])
    r = await _grav(sm, [_met(minuto=45, temperatura_c=30.0)])        # snapshot repetido: não conta 2x
    [(_, _, _, temp, *_)] = await _obs(sm)
    assert temp == 20.0 and r.gravadas == 0
    assert await _brutas(sm) == 3


async def test_chuva_nao_acumulada_soma_as_leituras_da_hora(sm):
    for m in (15, 30, 45, 60):
        await _grav(sm, [_lei(chuva=0.5, minuto=m, acum=False)])
    [(_, _, chuva, *_)] = await _obs(sm)
    assert chuva == 2.0


async def test_leitura_corrigida_pela_origem_substitui_a_anterior(sm):
    await _grav(sm, [_lei(chuva=1.0)])
    r = await _grav(sm, [_lei(chuva=2.0)])        # mesmo instante e chave, valor revisto
    assert r.gravadas == 1 and await _brutas(sm) == 1
    [(_, _, chuva, *_)] = await _obs(sm)
    assert chuva == 2.0


async def test_horas_nao_afetadas_nao_sao_recalculadas(sm):
    await _grav(sm, [_lei(hora=H0 - timedelta(hours=1), chuva=3.0)])
    r = await _grav(sm, [_lei(chuva=1.0)])
    assert (r.gravadas, r.publicadas) == (1, 1)
    assert [o[2] for o in await _obs(sm)] == [3.0, 1.0]


async def test_hora_vencida_sem_leitura_nova_fecha_na_execucao_seguinte(sm):
    # a última leitura da estação (10:45) está na hora 10:00; a seguinte já cai na hora 11:00
    await _grav(sm, [_lei(minuto=45)], [_est()], agora=H0 + timedelta(minutes=50))
    assert [o[7] for o in await _obs(sm)] == [False]
    r = await _grav(sm, [_lei(hora=H0 + timedelta(hours=1), chuva=0.2, minuto=15)],
                    agora=H0 + timedelta(hours=1, minutes=20))
    horas = {o[1]: (o[2], o[7]) for o in await _obs(sm)}
    assert horas[H0] == (1.0, True)                      # fechou, valor preservado
    assert horas[H0 + timedelta(hours=1)] == (0.2, False)
    assert r.publicadas == 2
    ultimas = {o["hora_utc"]: o["completa"] for _, e in (await _outbox(sm))[-1:] for o in e["payload"]["observacoes"]}
    assert True in ultimas.values()


async def test_hora_vencida_fecha_mesmo_sem_nenhuma_leitura_nova(sm):
    await _grav(sm, [_lei(minuto=45)], [_est()], agora=H0 + timedelta(minutes=50))
    r = await _grav(sm, [], agora=H0 + timedelta(hours=1, minutes=5))
    assert (r.gravadas, r.publicadas) == (1, 1)
    assert [o[7] for o in await _obs(sm)] == [True]
    r = await _grav(sm, [], agora=H0 + timedelta(hours=1, minutes=10))   # já fechada: nada a republicar
    assert (r.gravadas, r.publicadas) == (0, 0)


async def test_hora_vencida_alem_das_brutas_guardadas_nao_e_recalculada(sm):
    await _grav(sm, [_lei(minuto=45)], [_est()], agora=H0 + timedelta(minutes=50))
    r = await _grav(sm, [], agora=H0 + timedelta(days=5))
    assert r.gravadas == 0 and [o[7] for o in await _obs(sm)] == [False]
