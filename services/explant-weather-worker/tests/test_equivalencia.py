"""Equivalência entre fontes (change add-weather-source-inmet, 2.2): estação nova a até 200 m de outra fonte e com
o mesmo nome normalizado aponta para ela em `metadados.equivalente_a`, sem encadear."""
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from structlog.testing import capture_logs

from app.fontes.base import EstacaoBruta
from app.persistencia import distancia_m, gravar_coleta, normalizar_nome
from explant_shared.contratos import PayloadEstacaoDescoberta, validar

AGORA = datetime(2026, 12, 14, 16, tzinfo=timezone.utc)
LAT, LON = -22.9320, -43.2330          # ~Tijuca
GRAU_LAT_M = 111_195.0                 # metros por grau de latitude


def _est(codigo, nome, deslocamento_m=0.0, lat=LAT, lon=LON, **kw):
    return EstacaoBruta(codigo=codigo, nome=nome, lat=lat + deslocamento_m / GRAU_LAT_M, lon=lon,
                        tipo="meteorologica", **kw)


async def _grav(sm, fonte, *estacoes):
    with capture_logs() as logs:
        await gravar_coleta(sm, fonte, list(estacoes), [], AGORA)
    return [e for e in logs if e["event"] == "estacao_equivalente"]


async def _meta(sm, fonte, codigo):
    async with sm() as s:
        return (await s.execute(text("SELECT metadados FROM clima.estacao WHERE fonte = :f AND codigo = :c"),
                                {"f": fonte, "c": codigo})).scalar_one()


async def _descobertas(sm, fonte):
    async with sm() as s:
        envs = (await s.execute(text("SELECT envelope FROM clima.outbox WHERE routing_key = 'weather.station.discovered' "
                                     "ORDER BY id"))).scalars().all()
    saida = []
    for env in envs:
        _, payload = validar(json.dumps(env))
        assert isinstance(payload, PayloadEstacaoDescoberta)
        if payload.fonte == fonte:
            saida.append(payload)
    return saida


# ---- Funções puras -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("nome, esperado", [
    ("TIJUCA", "tijuca"),
    ("Estação Tijuca", "tijuca"),
    ("Est. Tijuca", "tijuca"),
    ("PCD - São Cristóvão", "sao cristovao"),
    ("Posto  Jacarepaguá-Tanque", "jacarepagua tanque"),
    ("Estação PCD Posto Barra", "barra"),
    ("Posto Avançado do Posto", "avancado do posto"),     # prefixo só no início
    ("Estação", ""),
    ("", ""),
])
def test_normalizar_nome(nome, esperado):
    assert normalizar_nome(nome) == esperado


def test_distancia_haversine():
    assert distancia_m(LAT, LON, LAT, LON) == 0
    assert distancia_m(LAT, LON, LAT + 200 / GRAU_LAT_M, LON) == pytest.approx(200, abs=1)
    assert distancia_m(-22.9, -43.2, -22.9, -43.19) == pytest.approx(1023, rel=0.01)   # 0,01° de lon a 22,9° S


# ---- Cenários da spec --------------------------------------------------------------------------------------

@pytest.mark.integracao
async def test_mesma_estacao_em_duas_fontes(sm):
    await _grav(sm, "alertario", _est("tijuca", "TIJUCA"))
    logs = await _grav(sm, "inmet-alertario", _est("A652", "Tijuca", deslocamento_m=50))
    assert (await _meta(sm, "inmet-alertario", "A652")) == {"equivalente_a": "alertario:tijuca"}
    assert (await _meta(sm, "alertario", "tijuca")) == {}
    [log] = logs
    assert (log["fonte"], log["codigo"], log["equivalente_a"]) == ("inmet-alertario", "A652", "alertario:tijuca")
    assert log["distancia_m"] == pytest.approx(50, abs=1)
    [pub] = await _descobertas(sm, "inmet-alertario")             # o contrato v1 aceita; o vínculo vai em metadados
    assert pub.metadados == {"equivalente_a": "alertario:tijuca"}


@pytest.mark.integracao
async def test_estacoes_vizinhas_diferentes(sm):
    await _grav(sm, "alertario", _est("tijuca", "Tijuca"))
    logs = await _grav(sm, "inmet", _est("A652", "Praça da Bandeira", deslocamento_m=150))
    assert logs == [] and (await _meta(sm, "inmet", "A652")) == {}


@pytest.mark.integracao
async def test_sem_encadeamento(sm):
    await _grav(sm, "alertario", _est("X", "Tijuca"))
    await _grav(sm, "inmet-alertario", _est("A652", "Tijuca", deslocamento_m=50))     # -> alertario:X
    await _grav(sm, "inmet", _est("A999", "Estação Tijuca", deslocamento_m=100))
    assert (await _meta(sm, "inmet", "A999")) == {"equivalente_a": "alertario:X"}     # e não inmet-alertario:A652


# ---- Bordas --------------------------------------------------------------------------------------------------

@pytest.mark.integracao
async def test_distancia_acima_de_200_m_nao_liga(sm):
    await _grav(sm, "alertario", _est("1", "Tijuca"))
    await _grav(sm, "inmet", _est("A1", "Tijuca", deslocamento_m=210))
    assert (await _meta(sm, "inmet", "A1")) == {}


@pytest.mark.integracao
async def test_vence_a_mais_proxima(sm):
    await _grav(sm, "alertario", _est("longe", "Tijuca", deslocamento_m=-150))
    await _grav(sm, "sibh", _est("perto", "Tijuca", deslocamento_m=100))      # a 250 m da outra: sem vínculo entre elas
    await _grav(sm, "inmet", _est("A1", "Tijuca"))
    assert (await _meta(sm, "inmet", "A1")) == {"equivalente_a": "sibh:perto"}


@pytest.mark.integracao
async def test_mesma_fonte_e_sem_coordenada_ou_nome_nao_ligam(sm):
    await _grav(sm, "alertario", _est("1", "Tijuca"))
    await _grav(sm, "alertario", _est("2", "Tijuca", deslocamento_m=10))             # mesma fonte
    await _grav(sm, "inmet", EstacaoBruta("A1", "Tijuca", None, None))                # sem posição
    await _grav(sm, "inmet", _est("A2", "Posto"))                                    # nome vazio após normalizar
    await _grav(sm, "inmet", _est("A3", ""))
    for fonte, codigo in (("alertario", "2"), ("inmet", "A1"), ("inmet", "A2"), ("inmet", "A3")):
        assert (await _meta(sm, fonte, codigo)) == {}


@pytest.mark.integracao
async def test_vinculo_fica_nas_coletas_seguintes_sem_republicar(sm):
    await _grav(sm, "alertario", _est("1", "Tijuca"))
    est = _est("A1", "Tijuca", deslocamento_m=30, metadados={"altitude_m": 12.0})
    await _grav(sm, "inmet", est)
    for _ in range(2):
        logs = await _grav(sm, "inmet", est)                                          # coletas seguintes
        assert logs == []
    assert (await _meta(sm, "inmet", "A1")) == {"altitude_m": 12.0, "equivalente_a": "alertario:1"}
    assert len(await _descobertas(sm, "inmet")) == 1                                  # nada mudou: sem evento novo


@pytest.mark.integracao
async def test_estacao_ja_conhecida_nao_ganha_vinculo_depois(sm):
    await _grav(sm, "inmet", _est("A1", "Tijuca"))
    await _grav(sm, "alertario", _est("1", "Tijuca", deslocamento_m=30))              # a nova vincula à existente
    await _grav(sm, "inmet", _est("A1", "Tijuca"))                                    # a antiga segue sem vínculo
    assert (await _meta(sm, "inmet", "A1")) == {}
    assert (await _meta(sm, "alertario", "1")) == {"equivalente_a": "inmet:A1"}
