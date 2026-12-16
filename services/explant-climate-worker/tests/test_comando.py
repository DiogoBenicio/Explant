"""Handler de climate.series.build sem banco: estações e cache simulados, NASA injetada (specs climate-series)."""
from datetime import date

import pytest

from app import cache, estacoes, nasa
from app.comando import Servico
from app.config import Config
from conftest import comando
from explant_shared import validar
from nasa_falsa import corpo

HOJE = date(2026, 1, 10)
CFG = Config(nasa_timeout_s=30)


class Nasa:
    """Consulta da NASA simulada: devolve a resposta falsa interpretada e guarda as chamadas."""

    def __init__(self, **kw):
        self.kw, self.chamadas, self.erro = kw, [], None

    async def __call__(self, lat, lon, inicio, fim, timeout_s):
        self.chamadas.append((lat, lon, inicio, fim, timeout_s))
        if self.erro:
            raise self.erro
        return nasa.interpretar(corpo(inicio, fim, **self.kw))


@pytest.fixture
def banco(monkeypatch):
    """Sem estação e sem cache; guarda o que seria gravado no cache."""
    estado = {"estacoes": {}, "cache": {}, "gravado": []}

    async def agregar(*_a, **_k):
        return estado["estacoes"]

    async def ler(sessao, lat, lon, ini, fim):
        return {d: v for d, v in estado["cache"].items() if ini <= d <= fim}

    async def gravar(sessao, lat, lon, dias):
        estado["gravado"].append((lat, lon, dict(dias)))
        return len(dias)

    monkeypatch.setattr(estacoes, "agregar", agregar)
    monkeypatch.setattr(cache, "ler", ler)
    monkeypatch.setattr(cache, "gravar", gravar)
    return estado


async def _tratar(sessao, env, fonte_nasa):
    s = Servico(CFG, consultar_nasa=fonte_nasa, hoje=lambda: HOJE)
    await s.tratar(sessao, env, validar(env.para_json())[1])
    return sessao.respostas()


async def test_serie_montada_152_dias_com_correlation_id(sessao, banco):
    env = comando()
    n = Nasa()
    [(rk, resp)] = await _tratar(sessao, env, n)
    assert rk == "climate.series.ready" and resp.type == "climate.series.ready"
    assert resp.correlation_id == env.correlation_id and resp.causation_id == str(env.message_id)
    dias = validar(resp.para_json())[1].dias
    assert len(dias) == 152 and dias[0].data == date(2024, 10, 15) and dias[-1].data == date(2025, 3, 15)
    assert {d.origem.tmax_c for d in dias} == {"nasa_power"}
    assert len(n.chamadas) == 1 and n.chamadas[0][:4] == (-40.0, -30.0, date(2024, 10, 15), date(2025, 3, 15))
    assert n.chamadas[0][4] == 30
    # a coordenada gravada no cache é a arredondada, e só dias completos entram
    assert banco["gravado"][0][2].keys() == set(d.data for d in dias)


async def test_coordenada_arredondada_a_4_casas_na_nasa_e_no_cache(sessao, banco):
    n = Nasa()
    await _tratar(sessao, comando(latitude=-18.918649, longitude=-48.277249, fim="2024-10-16"), n)
    assert n.chamadas[0][:2] == (-18.9186, -48.2772) and banco["gravado"][0][:2] == (-18.9186, -48.2772)


@pytest.mark.parametrize("kw", [
    {"inicio": "2025-03-15", "fim": "2024-10-15"},                 # intervalo invertido
    {"latitude": 91.0}, {"latitude": -90.5}, {"longitude": 181.0},
    {"inicio": "2024-01-01", "fim": "2025-02-05"},                 # 402 dias
    {"inicio": "2026-01-01", "fim": "2026-01-11"},                 # fim no futuro (hoje = 2026-01-10)
    {"inicio": "2026-01-01", "fim": "2026-01-10"},                 # dia corrente recusado (só dia fechado)
    {"inicio": "1980-12-31", "fim": "1981-01-10"},                 # antes da cobertura da NASA POWER
])
async def test_parametros_invalidos(sessao, banco, kw):
    n = Nasa()
    [(rk, resp)] = await _tratar(sessao, comando(**kw), n)
    assert rk == "climate.series.failed"
    p = validar(resp.para_json())[1]
    assert p.motivo == "parametros_invalidos" and p.datas_ausentes == []
    assert n.chamadas == []


async def test_limites_validos_400_dias_fim_ontem_e_inicio_1981(sessao, banco):
    ontem = HOJE - __import__("datetime").timedelta(days=1)
    ini400 = ontem - __import__("datetime").timedelta(days=399)
    [(rk, resp)] = await _tratar(sessao, comando(inicio=ini400.isoformat(), fim=ontem.isoformat()), Nasa())
    assert rk == "climate.series.ready" and len(validar(resp.para_json())[1].dias) == 400
    [(rk2, _)] = await _tratar(sessao.__class__(), comando(inicio="1981-01-01", fim="1981-01-03"), Nasa())
    assert rk2 == "climate.series.ready"


async def test_tmax_menor_que_tmin_vira_clima_indisponivel(sessao, banco):
    """Dado incoerente (a ET0 não tem raiz real): o dia fica em `datas_ausentes`."""
    ruim = date(2024, 10, 16)

    async def incoerente(lat, lon, inicio, fim, timeout_s):
        dias = nasa.interpretar(corpo(inicio, fim))
        dias[ruim]["tmax_c"] = 10.0  # abaixo da Tmin (20 ou mais)
        return dias

    [(rk, resp)] = await _tratar(sessao, comando(fim="2024-10-17"), incoerente)
    p = validar(resp.para_json())[1]
    assert rk == "climate.series.failed" and p.motivo == "clima_indisponivel" and p.datas_ausentes == [ruim]


async def test_valor_nao_finito_da_nasa_vira_dia_ausente(sessao, banco):
    ruim = date(2024, 10, 16)

    async def com_nan(lat, lon, inicio, fim, timeout_s):
        dias = nasa.interpretar(corpo(inicio, fim))
        dias[ruim]["chuva_mm"] = float("nan")
        return dias

    [(rk, resp)] = await _tratar(sessao, comando(fim="2024-10-17"), com_nan)
    assert rk == "climate.series.failed" and validar(resp.para_json())[1].datas_ausentes == [ruim]


async def test_nasa_fora_e_dia_sem_estacao(sessao, banco):
    n = Nasa()
    n.erro = nasa.NasaIndisponivel("timeout")
    env = comando(fim="2024-10-17")
    [(rk, resp)] = await _tratar(sessao, env, n)
    p = validar(resp.para_json())[1]
    assert rk == "climate.series.failed" and p.motivo == "clima_indisponivel"
    assert [d.isoformat() for d in p.datas_ausentes] == ["2024-10-15", "2024-10-16", "2024-10-17"]
    assert len(n.chamadas) == 1  # sem retentativa dentro do comando
    assert [r[0] for r in sessao.respostas()] == ["climate.series.failed"]


async def test_nasa_fora_lista_so_os_dias_sem_cache(sessao, banco):
    banco["cache"] = nasa.interpretar(corpo(date(2024, 10, 15), date(2024, 10, 16)))  # cobre 2 dos 4 dias
    n = Nasa()
    n.erro = nasa.NasaIndisponivel("timeout")
    [(rk, resp)] = await _tratar(sessao, comando(fim="2024-10-18"), n)
    p = validar(resp.para_json())[1]
    assert rk == "climate.series.failed" and p.motivo == "clima_indisponivel"
    assert [d.isoformat() for d in p.datas_ausentes] == ["2024-10-17", "2024-10-18"]
    assert len(n.chamadas) == 1 and n.chamadas[0][2:4] == (date(2024, 10, 17), date(2024, 10, 18))


async def test_nasa_com_dia_ausente(sessao, banco):
    d = date(2024, 10, 16)
    [(rk, resp)] = await _tratar(sessao, comando(fim="2024-10-17"), Nasa(ausentes={d: ("T2M_MIN",)}))
    p = validar(resp.para_json())[1]
    assert rk == "climate.series.failed" and p.motivo == "clima_indisponivel" and p.datas_ausentes == [d]


async def test_nasa_nao_e_consultada_se_as_estacoes_cobrem_tudo(sessao, banco):
    banco["estacoes"] = {date(2024, 10, 15) + __import__("datetime").timedelta(days=i):
                         {"tmax_c": (30.0, 3), "tmin_c": (20.0, 3), "chuva_mm": (0.0, 3), "rs_mj_m2": (20.0, 1)}
                         for i in range(3)}
    n = Nasa()
    [(rk, resp)] = await _tratar(sessao, comando(fim="2024-10-17"), n)
    assert rk == "climate.series.ready" and n.chamadas == []
    assert validar(resp.para_json())[1].dias[0].origem.tmax_c == "estacoes:3"


async def test_nasa_so_para_o_intervalo_dos_dias_sem_estacao(sessao, banco):
    cheio = {"tmax_c": (30.0, 1), "tmin_c": (20.0, 1), "chuva_mm": (0.0, 1), "rs_mj_m2": (20.0, 1)}
    banco["estacoes"] = {date(2024, 10, d): cheio for d in (15, 16, 19)}
    n = Nasa()
    [(rk, resp)] = await _tratar(sessao, comando(fim="2024-10-19"), n)
    assert rk == "climate.series.ready" and len(n.chamadas) == 1
    assert n.chamadas[0][2:4] == (date(2024, 10, 17), date(2024, 10, 18))
    origens = [d.origem.tmax_c for d in validar(resp.para_json())[1].dias]
    assert origens == ["estacoes:1", "estacoes:1", "nasa_power", "nasa_power", "estacoes:1"]


async def test_cache_completo_dispensa_a_nasa(sessao, banco):
    i, f = date(2024, 10, 15), date(2024, 10, 17)
    banco["cache"] = nasa.interpretar(corpo(i, f))
    n = Nasa()
    [(rk, _)] = await _tratar(sessao, comando(fim="2024-10-17"), n)
    assert rk == "climate.series.ready" and n.chamadas == [] and banco["gravado"] == []


async def test_cache_parcial_consulta_so_o_que_falta(sessao, banco):
    banco["cache"] = nasa.interpretar(corpo(date(2024, 10, 15), date(2024, 10, 16)))
    n = Nasa()
    [(rk, resp)] = await _tratar(sessao, comando(fim="2024-10-18"), n)
    assert rk == "climate.series.ready" and n.chamadas[0][2:4] == (date(2024, 10, 17), date(2024, 10, 18))
    assert len(validar(resp.para_json())[1].dias) == 4


async def test_tipo_inesperado_e_ignorado(sessao, banco):
    from explant_shared import Envelope
    env = Envelope.criar("pipeline.ping", {"sequencia": 1}, "teste")
    s = Servico(CFG, consultar_nasa=Nasa(), hoje=lambda: HOJE)
    await s.tratar(sessao, env, validar(env.para_json())[1])
    assert sessao.respostas() == []
