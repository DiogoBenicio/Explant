"""Estações (SQL em `leitura.*`), cache e handler contra o Postgres real.

Variáveis: TESTE_PG_CLIMATE_DSN (papel explant_climate) e TESTE_PG_PROJECTOR_DSN (dono de `leitura`,
faz o papel do projector). Os dados de estação usam a fonte `teste_climate` (apagada ao final), num ponto
do Atlântico (-40, -30) onde nenhuma estação real existe.
"""
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import cache, estacoes, nasa
from app.comando import Servico
from app.config import Config
from app.migracao import migrar
from conftest import comando
from explant_shared import validar
from nasa_falsa import corpo

pytestmark = pytest.mark.integracao
DSN_CLIMATE = os.environ.get("TESTE_PG_CLIMATE_DSN")
DSN_PROJECTOR = os.environ.get("TESTE_PG_PROJECTOR_DSN")
if not (DSN_CLIMATE and DSN_PROJECTOR):
    pytest.skip("defina TESTE_PG_CLIMATE_DSN e TESTE_PG_PROJECTOR_DSN", allow_module_level=True)

LAT, LON = -40.0, -30.0
FONTE = "teste_climate"
UTC = timezone.utc
CFG = Config(raio_km=30, cobertura_min_horas=20, nasa_timeout_s=5)
HOJE = date(2026, 1, 10)
D1 = date(2023, 3, 10)


class Banco:
    def __init__(self, clima, leitura):
        self.clima, self.leitura = clima, leitura
        self.sm = async_sessionmaker(clima, expire_on_commit=False)
        self.ids: list[str] = []

    async def estacao(self, codigo, lat, lon):
        async with self.leitura.begin() as c:
            await c.execute(
                text("INSERT INTO leitura.estacao (fonte, codigo, lat, lon, occurred_at) VALUES (:f, :c, :la, :lo, now()) "
                     "ON CONFLICT (fonte, codigo) DO UPDATE SET lat = :la, lon = :lo"),
                {"f": FONTE, "c": codigo, "la": lat, "lo": lon})

    async def horas(self, codigo, dia: date, horas, **campos):
        """Observações das `horas` (0-23, hora local de Brasília) do dia civil `dia`."""
        async with self.leitura.begin() as c:
            for h in horas:
                hora_utc = datetime(dia.year, dia.month, dia.day, tzinfo=UTC) + timedelta(hours=h + 3)
                v = {"temperatura_c": None, "chuva_mm": None, "radiacao_mj_m2": None, "qualidade": "ok", "completa": True}
                v.update({k: (x(h) if callable(x) else x) for k, x in campos.items()})
                await c.execute(
                    text("INSERT INTO leitura.observacao_horaria (fonte, codigo, hora_utc, temperatura_c, chuva_mm, "
                         "radiacao_mj_m2, qualidade, completa, occurred_at) VALUES (:f, :c, :h, :t, :ch, :r, :q, :co, now()) "
                         "ON CONFLICT (fonte, codigo, hora_utc) DO NOTHING"),
                    {"f": FONTE, "c": codigo, "h": hora_utc, "t": v["temperatura_c"], "ch": v["chuva_mm"],
                     "r": v["radiacao_mj_m2"], "q": v["qualidade"], "co": v["completa"]})

    async def agregar(self, inicio, fim, lat=LAT, lon=LON):
        async with self.sm.begin() as s:
            return await estacoes.agregar(s, lat, lon, inicio, fim, CFG.raio_km, CFG.cobertura_min_horas)

    async def executar(self, env, nasa_consulta=nasa.consultar):
        """Roda o handler numa transação e devolve (routing_key, envelope) da resposta gravada na outbox."""
        self.ids.append(str(env.message_id))
        servico = Servico(CFG, consultar_nasa=nasa_consulta, hoje=lambda: HOJE)
        async with self.sm.begin() as s:
            await servico.tratar(s, env, validar(env.para_json())[1])
        async with self.clima.connect() as c:
            linhas = (await c.execute(
                text("SELECT routing_key, envelope::text FROM climate.outbox WHERE envelope->>'causation_id' = :i"),
                {"i": str(env.message_id)})).all()
        from explant_shared import Envelope
        return [(rk, Envelope.de_json(e)) for rk, e in linhas]


@pytest.fixture
async def bd():
    clima, leitura = create_async_engine(DSN_CLIMATE), create_async_engine(DSN_PROJECTOR)
    await migrar(clima)
    b = Banco(clima, leitura)
    await _limpar(b)
    yield b
    await _limpar(b)
    await clima.dispose()
    await leitura.dispose()


async def _limpar(b: Banco):
    async with b.leitura.begin() as c:
        await c.execute(text("DELETE FROM leitura.observacao_horaria WHERE fonte = :f"), {"f": FONTE})
        await c.execute(text("DELETE FROM leitura.estacao WHERE fonte = :f"), {"f": FONTE})
    async with b.clima.begin() as c:
        await c.execute(text("DELETE FROM climate.nasa_cache WHERE lat = :la AND lon = :lo"), {"la": LAT, "lo": LON})
        if b.ids:
            await c.execute(text("DELETE FROM climate.outbox WHERE envelope->>'causation_id' = ANY(:ids)"), {"ids": b.ids})
            await c.execute(text("DELETE FROM climate.inbox WHERE message_id = ANY(CAST(:ids AS uuid[]))"), {"ids": b.ids})


def fake_nasa(**kw):
    chamadas = []

    async def consultar(lat, lon, inicio, fim, timeout_s):
        chamadas.append((inicio, fim))
        return nasa.interpretar(corpo(inicio, fim, **kw))

    consultar.chamadas = chamadas
    return consultar


# ---------- agregação das estações ----------

async def test_origem_mista_temperatura_de_duas_estacoes_sem_radiacao(bd):
    await bd.estacao("E1", LAT, LON)
    await bd.estacao("E2", LAT - 0.1, LON)  # ~11 km
    await bd.horas("E1", D1, range(24), temperatura_c=lambda h: 20.0 + h * 0.5, chuva_mm=0.5)       # 20..31,5 | 12 mm
    await bd.horas("E2", D1, range(24), temperatura_c=lambda h: 22.0 + h * 0.5, chuva_mm=1.0)       # 22..33,5 | 24 mm
    ag = (await bd.agregar(D1, D1))[D1]
    assert ag["tmax_c"] == (pytest.approx(32.5), 2) and ag["tmin_c"] == (pytest.approx(21.0), 2)
    assert ag["chuva_mm"] == (pytest.approx(18.0), 2)  # média das somas: (12 + 24) / 2
    assert "rs_mj_m2" not in ag

    n = fake_nasa()
    [(rk, resp)] = await bd.executar(comando(latitude=LAT, longitude=LON, inicio=D1.isoformat(), fim=D1.isoformat()), n)
    d = validar(resp.para_json())[1].dias[0]
    assert rk == "climate.series.ready"
    assert (d.origem.tmax_c, d.origem.tmin_c, d.origem.chuva_mm, d.origem.rs_mj_m2) == (
        "estacoes:2", "estacoes:2", "estacoes:2", "nasa_power")
    assert d.rs_mj_m2 == 18.0 and n.chamadas == [(D1, D1)]


async def test_estacao_com_dia_incompleto_cai_na_nasa(bd):
    await bd.estacao("E1", LAT, LON)
    await bd.horas("E1", D1, range(15), temperatura_c=25.0, chuva_mm=0.0, radiacao_mj_m2=1.0)
    assert await bd.agregar(D1, D1) == {}
    [(rk, resp)] = await bd.executar(comando(latitude=LAT, longitude=LON, inicio=D1.isoformat(), fim=D1.isoformat()), fake_nasa())
    d = validar(resp.para_json())[1].dias[0]
    assert rk == "climate.series.ready" and d.origem.tmax_c == "nasa_power" and d.tmax_c == 30.0


async def test_radiacao_nula_a_noite_cai_na_nasa_mas_zero_conta(bd):
    await bd.estacao("E1", LAT, LON)
    # nulo nas 12 horas da noite (18h-5h): só 12 valores -> sem cobertura de rs
    await bd.horas("E1", D1, range(24), temperatura_c=25.0, chuva_mm=0.0,
                   radiacao_mj_m2=lambda h: 2.0 if 6 <= h < 18 else None)
    ag = (await bd.agregar(D1, D1))[D1]
    assert "rs_mj_m2" not in ag and ag["tmax_c"] == (25.0, 1)
    # com zero à noite, as 24 horas cobrem e o dia usa a estação
    d2 = D1 + timedelta(days=1)
    await bd.horas("E1", d2, range(24), temperatura_c=25.0, chuva_mm=0.0,
                   radiacao_mj_m2=lambda h: 2.0 if 6 <= h < 18 else 0.0)
    assert (await bd.agregar(d2, d2))[d2]["rs_mj_m2"] == (pytest.approx(24.0), 1)
    [(rk, resp)] = await bd.executar(comando(latitude=LAT, longitude=LON, inicio=D1.isoformat(), fim=d2.isoformat()), fake_nasa())
    d_1, d_2 = validar(resp.para_json())[1].dias
    assert d_1.origem.rs_mj_m2 == "nasa_power" and d_2.origem.rs_mj_m2 == "estacoes:1"


async def test_sem_estacao_no_raio_tudo_da_nasa(bd):
    await bd.estacao("E3", LAT - 0.5, LON)  # ~55 km, fora dos 30 km
    await bd.horas("E3", D1, range(24), temperatura_c=25.0, chuva_mm=0.0, radiacao_mj_m2=1.0)
    assert await bd.agregar(D1, D1) == {}
    [(rk, resp)] = await bd.executar(comando(latitude=LAT, longitude=LON, inicio=D1.isoformat(), fim=D1.isoformat()), fake_nasa())
    assert set(validar(resp.para_json())[1].dias[0].origem.model_dump().values()) == {"nasa_power"}


async def test_horas_invalidas_nao_contam(bd):
    await bd.estacao("E1", LAT, LON)
    await bd.horas("E1", D1, range(0, 18), temperatura_c=25.0)                       # 18 válidas
    await bd.horas("E1", D1, range(18, 21), temperatura_c=25.0, qualidade="suspeita")  # 3 suspeitas
    await bd.horas("E1", D1, range(21, 24), temperatura_c=25.0, completa=False)        # 3 incompletas
    assert await bd.agregar(D1, D1) == {}
    await bd.horas("E1", D1 + timedelta(days=1), range(24), temperatura_c=25.0)
    assert list(await bd.agregar(D1, D1 + timedelta(days=1))) == [D1 + timedelta(days=1)]


async def test_dia_civil_de_brasilia_utc_menos_3(bd):
    await bd.estacao("E1", LAT, LON)
    # 24 horas locais do dia D (03:00Z de D até 02:00Z de D+1) e uma hora do dia seguinte
    await bd.horas("E1", D1, range(24), temperatura_c=lambda h: 10.0 + h, chuva_mm=1.0)
    await bd.horas("E1", D1 + timedelta(days=1), [0], temperatura_c=99.0, chuva_mm=50.0)  # 03:00Z de D+1
    ag = await bd.agregar(D1, D1 + timedelta(days=1))
    assert ag[D1]["tmax_c"][0] == 33.0 and ag[D1]["tmin_c"][0] == 10.0 and ag[D1]["chuva_mm"][0] == 24.0
    assert D1 + timedelta(days=1) not in ag  # 1 hora só: sem cobertura


# ---------- cache ----------

@respx.mock
async def test_pedido_repetido_consulta_a_nasa_so_uma_vez(bd):
    rota = respx.get(nasa.URL).respond(json=corpo(D1, D1 + timedelta(days=4)))
    env = dict(latitude=LAT, longitude=LON, inicio=D1.isoformat(), fim=(D1 + timedelta(days=4)).isoformat())
    [(rk1, r1)] = await bd.executar(comando(**env))
    [(rk2, r2)] = await bd.executar(comando(**env))
    assert rk1 == rk2 == "climate.series.ready" and rota.call_count == 1
    assert validar(r1.para_json())[1] == validar(r2.para_json())[1]
    async with bd.clima.connect() as c:
        n = (await c.execute(text("SELECT count(*) FROM climate.nasa_cache WHERE lat = :a AND lon = :o"), {"a": LAT, "o": LON})).scalar()
    assert n == 5


@respx.mock
async def test_dia_com_menos_999_nao_vai_para_o_cache(bd):
    ruim = D1 + timedelta(days=1)
    respx.get(nasa.URL).respond(json=corpo(D1, D1 + timedelta(days=2), ausentes={ruim: ("T2M_MAX",)}))
    [(rk, resp)] = await bd.executar(comando(latitude=LAT, longitude=LON, inicio=D1.isoformat(), fim=(D1 + timedelta(days=2)).isoformat()))
    p = validar(resp.para_json())[1]
    assert rk == "climate.series.failed" and p.datas_ausentes == [ruim]
    async with bd.sm.begin() as s:
        assert sorted(await cache.ler(s, LAT, LON, D1, D1 + timedelta(days=2))) == [D1, D1 + timedelta(days=2)]


async def test_validade_do_cache_provisorio_24h_e_consolidado_sem_prazo(bd):
    """Sem prazo só o valor obtido mais de 90 dias depois do dia; antes disso expira em 24 h."""
    recente, velho, provisorio = datetime.now(UTC).date() - timedelta(days=10), D1, D1 + timedelta(days=1)  # relógio real: o SQL usa now()
    v = {"tmax_c": 1.0, "tmin_c": 1.0, "chuva_mm": 1.0, "rs_mj_m2": 1.0}
    async with bd.sm.begin() as s:
        await cache.gravar(s, LAT, LON, {recente: v, velho: v, provisorio: v})
    async def obtido(dia, sql):
        async with bd.sm.begin() as s:
            await s.execute(text(f"UPDATE climate.nasa_cache SET obtido_em = {sql} "
                                 "WHERE lat = :a AND lon = :o AND data = :d"), {"a": LAT, "o": LON, "d": dia})

    async def lidos():
        async with bd.sm.begin() as s:
            return set(await cache.ler(s, LAT, LON, velho, recente))

    # `provisorio` foi obtido (simulado) 10 dias depois do dia, há muito mais de 24 h: expirou
    await obtido(provisorio, "CAST(data + 10 AS timestamp) AT TIME ZONE 'UTC'")
    assert await lidos() == {recente, velho}  # recente: obtido agora; velho: obtido 3 anos depois do dia
    await obtido(recente, "now() - interval '25 hours'")
    assert await lidos() == {velho}  # recente é provisório e passou de 24 h; velho segue sem prazo
    await obtido(velho, "CAST(data + 100 AS timestamp) AT TIME ZONE 'UTC'")
    assert await lidos() == {velho}  # obtido 100 dias depois do dia: consolidado
    await obtido(velho, "CAST(data + 89 AS timestamp) AT TIME ZONE 'UTC'")
    assert await lidos() == set()  # obtido 89 dias depois: ainda provisório e velho de 24 h
    # coordenada exata: outra coordenada não aproveita o cache
    await obtido(velho, "CAST(data + 100 AS timestamp) AT TIME ZONE 'UTC'")
    async with bd.sm.begin() as s:
        assert await cache.ler(s, LAT, LON + 0.0001, velho, recente) == {}


async def test_falha_de_nasa_vira_failed_na_outbox_sem_excecao(bd):
    async def fora(*_a):
        raise nasa.NasaIndisponivel("timeout")

    [(rk, resp)] = await bd.executar(comando(latitude=LAT, longitude=LON, inicio=D1.isoformat(), fim=D1.isoformat()), fora)
    p = validar(resp.para_json())[1]
    assert rk == "climate.series.failed" and p.motivo == "clima_indisponivel" and p.datas_ausentes == [D1]
