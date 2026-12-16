from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.fontes.alertario import FonteAlertaRio
from app.fontes.base import ContratoQuebrado, Fonte, Janela

FIX = Path(__file__).parent / "fixtures"
JANELA = Janela(datetime(2026, 3, 10, tzinfo=timezone.utc), datetime(2026, 3, 11, tzinfo=timezone.utc))


def fonte(corpo: bytes) -> FonteAlertaRio:
    async def obter(url: str) -> bytes:
        return corpo
    return FonteAlertaRio(obter, url="http://x/Chuvas.xml")


def arq(nome: str) -> bytes:
    return (FIX / nome).read_bytes()


def test_implementa_fonte():
    f = fonte(b"")
    assert isinstance(f, Fonte) and f.id == "alertario" and f.requer_credencial is False


async def test_leitura_do_xml():
    f = fonte(arq("alertario_minimo.xml"))
    est = {e.codigo: e for e in await f.estacoes()}
    assert est["1"].uf == "RJ" and est["1"].tipo == "meteorologica"
    assert est["1"].metadados == {"bacia": "Zona Sul", "type": "met"}
    assert est["2"].tipo == "pluviometrica"
    assert est["3"].lat is None and est["3"].lon is None  # (0,0) rejeitada

    lei = await f.coletar(JANELA)
    chuva = next(l for l in lei if l.codigo_estacao == "1" and "chuva_mm" in l.valores)
    assert chuva.valores == {"chuva_mm": 3.2} and chuva.acumulado_60min
    assert chuva.instante == datetime(2026, 3, 10, 17, 15, tzinfo=timezone.utc)  # 14:15 BRT
    met = next(l for l in lei if l.codigo_estacao == "1" and "chuva_mm" not in l.valores)
    assert met.valores == {"temperatura_c": 31.4, "pressao_hpa": 1006.5}  # umidade "None" some
    assert not met.acumulado_60min
    assert not any(l.codigo_estacao == "3" for l in lei)  # h01 "None"
    assert all("m05" not in l.valores for l in lei)


async def test_leitura_no_fim_da_hora():
    lei = await fonte(arq("alertario_minimo.xml")).coletar(JANELA)
    l = next(l for l in lei if l.codigo_estacao == "2")
    assert l.valores == {"chuva_mm": 4.0}
    assert l.instante == datetime(2026, 3, 10, 18, 0, tzinfo=timezone.utc)  # 15:00 BRT, bruto


@pytest.mark.parametrize("corpo", [
    b'<?xml version="1.0"?><!DOCTYPE estacoes [<!ENTITY x "a">]><estacoes><estacao id="1"/></estacoes>',
    b'<?xml version="1.0"?><!DOCTYPE estacoes [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
    b'<estacoes><estacao id="1" nome="&x;"/></estacoes>',
])
async def test_xml_malicioso(corpo):
    with pytest.raises(ContratoQuebrado):
        await fonte(corpo).coletar(JANELA)
    with pytest.raises(ContratoQuebrado):
        await fonte(corpo).estacoes()


@pytest.mark.parametrize("corpo", [b"", b"nao e xml", b"<html/>", b"<estacoes/>",
                                   b"<estacoes><estacao nome='s/id'/></estacoes>"])
async def test_xml_inesperado(corpo):
    with pytest.raises(ContratoQuebrado):
        await fonte(corpo).coletar(JANELA)


async def test_fixture_real():
    f = fonte(arq("alertario.xml"))
    assert len(await f.estacoes()) == 33
    lei = await f.coletar(JANELA)
    assert any(l.acumulado_60min for l in lei)
    assert all(l.instante.tzinfo is not None for l in lei)


def _xml(estacoes: str, hora="2026-03-10T14:20:00") -> bytes:
    return f'<estacoes hora="{hora}">{estacoes}</estacoes>'.encode()


async def test_ano_absurdo_isola_so_a_estacao_ruim():
    corpo = _xml(
        '<estacao id="1"><chuvas h01="2.0" hora="0001-01-01T00:00:00"/></estacao>'
        '<estacao id="2"><chuvas h01="5.0" hora="9999-12-31T23:59:59"/></estacao>'
        '<estacao id="3"><chuvas h01="1.0" hora="2026-03-10T14:15:00"/></estacao>')
    lei = await fonte(corpo).coletar(JANELA)
    assert [(l.codigo_estacao, l.valores) for l in lei] == [("3", {"chuva_mm": 1.0})]


async def test_estacao_sem_chuvas_mantem_met():
    corpo = _xml('<estacao id="1"><met temperatura="25.5" umidade="None" pressao="1010"/></estacao>')
    lei = await fonte(corpo).coletar(JANELA)
    assert len(lei) == 1 and lei[0].valores == {"temperatura_c": 25.5, "pressao_hpa": 1010.0}
    assert lei[0].instante == datetime(2026, 3, 10, 17, 20, tzinfo=timezone.utc)  # hora da raiz, BRT


async def test_id_duplicado_mantem_a_primeira():
    corpo = _xml(
        '<estacao id="1" nome="A"><chuvas h01="1.0" hora="2026-03-10T14:15:00"/></estacao>'
        '<estacao id="1" nome="B"><chuvas h01="9.0" hora="2026-03-10T14:15:00"/></estacao>')
    f = fonte(corpo)
    assert [e.nome for e in await f.estacoes()] == ["A"]
    assert [l.valores["chuva_mm"] for l in await f.coletar(JANELA)] == [1.0]


@pytest.mark.parametrize("texto", ["1_000", "1_0.5", "nan", "inf"])
def test_numero_rejeita_underscore_e_nao_finito(texto):
    from app.fontes.alertario import _numero
    assert _numero(texto) is None
