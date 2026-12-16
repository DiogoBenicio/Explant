import asyncio
import time
from email.utils import formatdate

import httpx
import pytest
import respx
from structlog.testing import capture_logs

from app.fontes.base import MAX_BYTES_PADRAO, CorpoGrande, ErroAutenticacao, ErroFonte
from app import http as http_mod
from app.http import ClienteHttp, interpretar_retry_after

URL = "http://origem.test/dados"


class Relogio:
    """Relógio falso: dormir avança o tempo sem esperar."""

    def __init__(self, t=1_000_000.0):
        self.t = t
        self.esperas: list[float] = []

    def agora(self):
        return self.t

    async def dormir(self, s):
        self.esperas.append(s)
        self.t += s


@pytest.fixture(autouse=True)
def _limites_limpos():
    http_mod.reiniciar_limites()
    yield
    http_mod.reiniciar_limites()


@pytest.fixture
def rel():
    return Relogio()


def cliente(rel, rate=1000.0):
    return ClienteHttp("teste", rate, relogio=rel.agora, dormir=rel.dormir)


@respx.mock
async def test_origem_pede_espera_bloqueia_host_ate_retry_after(rel):
    t0 = rel.t
    rota = respx.get(URL).mock(side_effect=[httpx.Response(429, headers={"Retry-After": "60"}), httpx.Response(200, text="ok")])
    async with cliente(rel) as c:
        r = await c.get(URL)
    assert r.text == "ok" and rota.call_count == 2
    assert rel.t - t0 >= 60
    assert sum(rel.esperas) >= 60 - 1e-6


@respx.mock
async def test_retry_after_em_data_http(rel):
    alvo = rel.t + 45
    respx.get(URL).mock(side_effect=[httpx.Response(429, headers={"Retry-After": formatdate(alvo, usegmt=True)}), httpx.Response(200)])
    async with cliente(rel) as c:
        await c.get(URL)
    assert rel.t >= alvo - 1


def test_interpretar_retry_after():
    assert interpretar_retry_after("60", 0) == 60
    assert interpretar_retry_after("lixo", 0) is None
    assert interpretar_retry_after(None, 0) is None
    assert interpretar_retry_after("-5", 0) == 0
    assert interpretar_retry_after("99999999", 0) == 3600


@respx.mock
async def test_esgota_tentativas_levanta_erro_fonte(rel):
    rota = respx.get(URL).mock(return_value=httpx.Response(500))
    async with cliente(rel) as c:
        with pytest.raises(ErroFonte) as e:
            await c.get(URL)
    assert rota.call_count == 3
    assert "?" not in str(e.value)


@respx.mock
async def test_timeout_e_erro_de_rede_tem_retentativa(rel):
    rota = respx.get(URL).mock(side_effect=[httpx.ConnectTimeout("x"), httpx.ConnectError("y"), httpx.Response(200)])
    async with cliente(rel) as c:
        assert (await c.get(URL)).status_code == 200
    assert rota.call_count == 3


@respx.mock
async def test_4xx_nao_retenta(rel):
    rota = respx.get(URL).mock(return_value=httpx.Response(404))
    async with cliente(rel) as c:
        with pytest.raises(ErroFonte):
            await c.get(URL)
    assert rota.call_count == 1


@pytest.mark.parametrize("status", [401, 403])
@respx.mock
async def test_autenticacao(rel, status):
    rota = respx.get(URL).mock(return_value=httpx.Response(status))
    async with cliente(rel) as c:
        with pytest.raises(ErroAutenticacao):
            await c.get(URL)
    assert rota.call_count == 1


@respx.mock
async def test_taxa_respeitada_nenhuma_janela_de_1s_excede_o_limite():
    rate = 20.0
    respx.get(URL).mock(return_value=httpx.Response(200))
    with capture_logs() as logs:
        async with ClienteHttp("teste", rate) as c:
            await asyncio.gather(*(c.get(URL) for _ in range(6)))
    ts = sorted(l["instante"] for l in logs if l["event"] == "http_requisicao")
    assert len(ts) == 6
    for i, t in enumerate(ts):
        assert sum(1 for u in ts if t <= u < t + 1.0) <= rate
    # espaçamento mínimo ~ 1/rate (folga para jitter do relógio)
    assert all(b - a >= 1 / rate * 0.8 for a, b in zip(ts, ts[1:]))


@respx.mock
async def test_hosts_diferentes_tem_clientes_separados(rel):
    respx.get("http://a.test/x").mock(return_value=httpx.Response(200))
    respx.get("http://b.test/x").mock(return_value=httpx.Response(200))
    async with cliente(rel) as c:
        await c.get("http://a.test/x")
        await c.get("http://b.test/x")
        assert len(c._hosts) == 2


@respx.mock
async def test_segredo_fora_do_log_e_do_erro(rel):
    respx.get(URL).mock(return_value=httpx.Response(500))
    with capture_logs() as logs:
        async with cliente(rel) as c:
            with pytest.raises(ErroFonte) as e:
                await c.get(URL, params={"token": "SEGREDO123"}, headers={"Authorization": "Bearer SEGREDO123"})
    assert "SEGREDO123" not in repr(logs) and "SEGREDO123" not in str(e.value)
    assert {"host", "status", "duracao_ms"} <= set(logs[0])
    assert logs[0]["host"] == "origem.test" and logs[0]["status"] == 500


@respx.mock
async def test_corpo_acima_do_teto_e_erro_sem_retentativa(rel):
    rota = respx.get(URL).mock(return_value=httpx.Response(200, content=b"x" * (http_mod.MAX_BYTES + 1)))
    async with cliente(rel) as c:
        with pytest.raises(CorpoGrande, match="bytes"):
            await c.get(URL)
    assert rota.call_count == 1


@respx.mock
async def test_corpo_no_teto_passa(rel):
    respx.get(URL).mock(return_value=httpx.Response(200, content=b"x" * http_mod.MAX_BYTES))
    async with cliente(rel) as c:
        r = await c.get(URL)
    assert len(r.content) == http_mod.MAX_BYTES


async def test_prazo_total_estoura_como_falha_transitoria(rel, monkeypatch):
    monkeypatch.setattr(http_mod, "PRAZO_TOTAL_S", 0.05)

    async def lento(request):
        await asyncio.sleep(1)
        return httpx.Response(200)

    c = ClienteHttp("teste", 1000.0, relogio=rel.agora, dormir=rel.dormir,
                    transport=httpx.MockTransport(lento), tentativas=2)
    async with c:
        with pytest.raises(ErroFonte, match="PrazoTotal"):
            await c.get(URL)


@respx.mock
async def test_limitador_e_bloqueio_compartilhados_entre_clientes(rel):
    respx.get(URL).mock(side_effect=[httpx.Response(429, headers={"Retry-After": "60"}), httpx.Response(200), httpx.Response(200)])
    async with cliente(rel, rate=1000.0) as a, ClienteHttp("outra", 5.0, relogio=rel.agora, dormir=rel.dormir) as b:
        await a.get(URL)  # bloqueia o host por 60 s
        t = rel.t
        await b.get(URL)
        assert rel.t == t  # já passou o bloqueio dentro do retry de `a`
        assert a._hosts["origem.test"].limitador is b._hosts["origem.test"].limitador
        assert a._hosts["origem.test"].limitador.time_period == pytest.approx(0.2)


@respx.mock
async def test_bloqueio_de_uma_fonte_atinge_a_outra(rel):
    respx.get(URL).mock(return_value=httpx.Response(200))
    async with cliente(rel) as a, cliente(rel) as b:
        a._host(URL).bloqueado_ate = rel.t + 30
        await b.get(URL)
    assert sum(rel.esperas) >= 30 - 1e-6


@pytest.mark.parametrize("valor", ["nan", "inf", "-inf"])
def test_retry_after_nao_finito_ignorado(valor):
    assert interpretar_retry_after(valor, 0.0) is None


@respx.mock
@pytest.mark.parametrize("status,tentativas", [(501, 1), (505, 1), (404, 1), (502, 3), (503, 3), (504, 3), (500, 3)])
async def test_so_alguns_status_sao_retentados(rel, status, tentativas):
    rota = respx.get(URL).mock(return_value=httpx.Response(status))
    async with cliente(rel) as c:
        with pytest.raises(ErroFonte):
            await c.get(URL)
    assert rota.call_count == tentativas


@respx.mock
async def test_post_envia_json_e_cabecalho_sem_cache(rel):
    rota = respx.post(URL).mock(return_value=httpx.Response(200, json={"token": "t"}))
    async with cliente(rel) as c:
        a = await c.post(URL, json={"u": 1}, headers={"X-K": "v"})
        await c.post(URL, json={"u": 1}, headers={"X-K": "v"})
    assert a.json() == {"token": "t"}
    assert rota.call_count == 2
    assert rota.calls[0].request.headers["X-K"] == "v"


@respx.mock
async def test_post_401_e_erro_de_autenticacao_sem_retentativa(rel):
    rota = respx.post(URL).mock(return_value=httpx.Response(401))
    async with cliente(rel) as c:
        with pytest.raises(ErroAutenticacao):
            await c.post(URL, data={"a": "b"})
    assert rota.call_count == 1


@respx.mock
async def test_post_503_retenta(rel):
    rota = respx.post(URL).mock(side_effect=[httpx.Response(503), httpx.Response(200, content=b"ok")])
    async with cliente(rel) as c:
        r = await c.post(URL, json={})
    assert r.content == b"ok" and rota.call_count == 2


@respx.mock
async def test_post_nao_loga_cabecalho_nem_corpo(rel):
    respx.post(URL).mock(return_value=httpx.Response(200, content=b"x"))
    with capture_logs() as logs:
        async with cliente(rel) as c:
            await c.post(URL, json={"senha": "SEGREDO-CORPO"}, headers={"Authorization": "SEGREDO-CAB"})
    assert logs and "SEGREDO" not in str(logs)


def test_teto_padrao_tem_uma_definicao_so():
    assert http_mod.MAX_BYTES is MAX_BYTES_PADRAO or http_mod.MAX_BYTES == MAX_BYTES_PADRAO == 5 * 1024 * 1024


@respx.mock
async def test_post_acima_do_teto_e_erro(rel):
    respx.post(URL).mock(return_value=httpx.Response(200, content=b"x" * (http_mod.MAX_BYTES + 1)))
    async with cliente(rel) as c:
        with pytest.raises(CorpoGrande, match="bytes"):
            await c.post(URL, json={})


@respx.mock
async def test_teto_proprio_maior_aceita_corpo_de_6mb(rel):
    respx.get(URL).mock(return_value=httpx.Response(200, content=b"x" * (6 * 1024 * 1024)))
    async with ClienteHttp("teste", 1000.0, relogio=rel.agora, dormir=rel.dormir, max_bytes=20 * 1024 * 1024) as c:
        assert len((await c.get(URL)).content) == 6 * 1024 * 1024


@respx.mock
async def test_teto_proprio_menor_recusa(rel):
    respx.get(URL).mock(return_value=httpx.Response(200, content=b"x" * 11))
    async with ClienteHttp("teste", 1000.0, relogio=rel.agora, dormir=rel.dormir, max_bytes=10) as c:
        with pytest.raises(CorpoGrande, match="10 bytes"):
            await c.get(URL)


@pytest.mark.parametrize("valor", [0, -1, http_mod.MAX_BYTES_LIMITE + 1])
def test_max_bytes_invalido_falha(valor):
    with pytest.raises(ValueError):
        ClienteHttp("teste", 1.0, max_bytes=valor)


def test_max_bytes_no_limite_de_50mb_aceito():
    assert ClienteHttp("teste", 1.0, max_bytes=50 * 1024 * 1024).max_bytes == 50 * 1024 * 1024


@respx.mock
async def test_url_com_credencial_nao_vaza_pelo_log_do_httpx(rel, caplog):
    import logging

    url = "https://api.exemplo.test/token/estacao/2026-12-16/2026-12-16/A001/SEGREDO123"
    respx.get(url).mock(return_value=httpx.Response(200, text="[]"))
    with capture_logs() as eventos:
        async with cliente(rel) as c:
            await c.get(url)
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING
    assert "SEGREDO123" not in caplog.text
    assert "SEGREDO123" not in repr(eventos)
