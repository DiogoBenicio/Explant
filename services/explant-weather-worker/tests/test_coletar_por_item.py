"""coletar_por_item (design P8): erro por item, prazo e propagação de autenticação."""
import asyncio

import pytest

from structlog.testing import capture_logs

from app.fontes.base import Contexto, ContratoQuebrado, CorpoGrande, ErroAutenticacao, ErroFonte, coletar_por_item


def _ctx(prazo=None):
    async def obter(url):
        return b""
    return Contexto(obter=obter, prazo=prazo)


async def test_uma_estacao_com_erro_degrada():
    async def fn(i):
        if i == "b":
            raise ErroFonte("x: origem.test respondeu HTTP 404")
        return [i]
    ctx = _ctx()
    ctx.fonte = "ana"
    with capture_logs() as logs:
        assert await coletar_por_item(["a", "b", "c"], fn, ctx) == ["a", "c"]
    assert ctx.degradado == "1 de 3 itens com falha (último: x: origem.test respondeu HTTP 404)"
    [aviso] = [e for e in logs if e["event"] == "item_falhou"]
    assert (aviso["fonte"], aviso["motivo"]) == ("ana", "x: origem.test respondeu HTTP 404")


async def test_todas_com_erro_falha():
    async def fn(i):
        raise ErroFonte(f"falha {i}")
    ctx = _ctx()
    with pytest.raises(ErroFonte, match=r"2 de 2 itens com falha \(último: falha b\)"):
        await coletar_por_item(["a", "b"], fn, ctx)


async def test_credencial_recusada_no_meio_propaga():
    chamados = []

    async def fn(i):
        chamados.append(i)
        if i == "b":
            raise ErroAutenticacao("401")
        return [i]
    with pytest.raises(ErroAutenticacao):
        await coletar_por_item(["a", "b", "c"], fn, _ctx())
    assert chamados == ["a", "b"]


async def test_contrato_quebrado_propaga():
    async def fn(i):
        raise ContratoQuebrado("fmt")
    with pytest.raises(ContratoQuebrado):
        await coletar_por_item(["a"], fn, _ctx())


async def test_corpo_acima_do_teto_propaga_e_nao_degrada():
    chamados = []

    async def fn(i):
        chamados.append(i)
        if i == "b":
            raise CorpoGrande("origem.test respondeu mais de 5242880 bytes")
        return [i]
    ctx = _ctx()
    with pytest.raises(CorpoGrande):
        await coletar_por_item(["a", "b", "c"], fn, ctx)
    assert chamados == ["a", "b"] and ctx.degradado is None


async def test_prazo_esgotado_sem_falha_de_item():
    loop = asyncio.get_running_loop()
    ctx = _ctx(prazo=loop.time() + 0.05)
    chamados = []

    async def fn(i):
        chamados.append(i)
        if i == "b":
            await asyncio.sleep(5)
        return [i]
    assert await coletar_por_item(["a", "b", "c"], fn, ctx) == ["a"]
    assert chamados == ["a", "b"]
    assert ctx.degradado is None


async def test_prazo_ja_vencido_nenhum_tentado_sem_erro():
    loop = asyncio.get_running_loop()
    ctx = _ctx(prazo=loop.time() - 1)

    async def fn(i):
        raise AssertionError("não deveria rodar")
    assert await coletar_por_item(["a"], fn, ctx) == []
    assert ctx.degradado is None


async def test_falha_mais_corte_por_prazo_degrada_so_pelo_item():
    loop = asyncio.get_running_loop()
    ctx = _ctx(prazo=loop.time() + 0.05)

    async def fn(i):
        if i == "a":
            return ["a"]
        if i == "b":
            raise ErroFonte("x")
        await asyncio.sleep(5)
    assert await coletar_por_item(["a", "b", "c"], fn, ctx) == ["a"]
    assert ctx.degradado == "1 de 2 itens com falha (último: x)"
