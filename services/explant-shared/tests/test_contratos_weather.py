import pytest

from explant_shared import Envelope, PayloadInvalido, validar
from explant_shared.contratos import LOTE_MAXIMO, WEATHER_LOTE_EVENTO, lote_evento


def _v(tipo, payload):
    return validar(Envelope.criar(tipo, payload, "weather-worker").para_json())[1]


def _obs(**kw):
    d = {"codigo": "E1", "hora_utc": "2026-01-01T10:00:00Z", "chuva_mm": 2.0, "completa": True}
    d.update(kw)
    return d


def test_estacao_valida_e_malformada():
    p = _v("weather.station.discovered", {"fonte": "alertario", "codigo": "E1", "nome": "Rio",
           "lat": -22.9, "lon": -43.2, "tipo": "pluv", "municipio": "Rio", "uf": "RJ", "metadados": {}})
    assert p.uf == "RJ"
    with pytest.raises(PayloadInvalido):
        _v("weather.station.discovered", {"fonte": "alertario", "codigo": "E1", "lat": 99})
    with pytest.raises(PayloadInvalido):
        _v("weather.station.discovered", {"fonte": "a", "codigo": "E1", "extra": 1})


def test_observacoes_validas_e_nulas():
    p = _v("weather.observation.collected", {"fonte": "alertario", "observacoes": [_obs()]})
    o = p.observacoes[0]
    assert o.chuva_mm == 2.0 and o.temperatura_c is None and o.qualidade == "ok"
    assert o.hora_utc.utcoffset().total_seconds() == 0


def test_observacoes_malformadas():
    for ruim in (
        {"fonte": "a", "observacoes": []},
        {"fonte": "a", "observacoes": [_obs(qualidade="xx")]},
        {"fonte": "a", "observacoes": [_obs(chuva_mm="abc")]},
        {"fonte": "a"},
    ):
        with pytest.raises(PayloadInvalido):
            _v("weather.observation.collected", ruim)


def test_lote_no_limite_e_acima():
    ok = {"fonte": "a", "observacoes": [_obs(codigo=f"E{i}") for i in range(LOTE_MAXIMO)]}
    assert len(_v("weather.observation.collected", ok).observacoes) == LOTE_MAXIMO
    ok["observacoes"].append(_obs(codigo="extra"))
    with pytest.raises(PayloadInvalido):
        _v("weather.observation.collected", ok)


@pytest.mark.parametrize("hora", [
    "2026-01-01T10:30:00Z", "2026-01-01T10:00:05Z", "2026-01-01T10:00:00",
    "2026-01-01T10:00:00-03:00",
])
def test_hora_invalida(hora):
    with pytest.raises(PayloadInvalido):
        _v("weather.observation.collected", {"fonte": "a", "observacoes": [_obs(hora_utc=hora)]})


def test_saude_com_execucao():
    p = _v("weather.source.health", {"fonte": "alertario", "nome": "Alerta Rio", "habilitada": True,
           "status": "ok", "ultimo_sucesso": "2026-01-01T10:00:00Z",
           "execucao": {"inicio": "2026-01-01T10:00:00Z", "fim": "2026-01-01T10:00:03Z",
                        "requisicoes": 1, "gravadas": 5, "erros": 0}})
    assert p.execucao.gravadas == 5


def test_saude_desabilitada_sem_execucao():
    p = _v("weather.source.health", {"fonte": "inmet", "nome": "INMET", "habilitada": False,
           "status": "desabilitada", "ultimo_sucesso": None, "execucao": None})
    assert p.habilitada is False and p.execucao is None
    p2 = _v("weather.source.health", {"fonte": "inmet", "habilitada": False, "status": "desabilitada"})
    assert p2.execucao is None


@pytest.mark.parametrize("ruim", [
    {"fonte": "a", "habilitada": True, "status": "quebrada"},
    {"fonte": "a", "status": "ok"},
    {"fonte": "a", "habilitada": True, "status": "ok", "execucao": {"inicio": "x"}},
])
def test_saude_malformada(ruim):
    with pytest.raises(PayloadInvalido):
        _v("weather.source.health", ruim)


def test_lote_maximo_fixo_e_lote_do_produtor_limitado(monkeypatch):
    assert LOTE_MAXIMO == 500 and WEATHER_LOTE_EVENTO <= LOTE_MAXIMO
    monkeypatch.setenv("WEATHER_LOTE_EVENTO", "100000")
    assert lote_evento() == LOTE_MAXIMO
    monkeypatch.setenv("WEATHER_LOTE_EVENTO", "50")
    assert lote_evento() == 50
    monkeypatch.setenv("WEATHER_LOTE_EVENTO", "0")
    assert lote_evento() == 1
    monkeypatch.setenv("WEATHER_LOTE_EVENTO", "x")
    assert lote_evento() == LOTE_MAXIMO
