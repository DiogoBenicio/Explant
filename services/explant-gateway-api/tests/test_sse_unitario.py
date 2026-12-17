"""Cenários SSE da spec api-gateway sem broker: gerador alimentado por fila em memória e leitura falsa."""
import asyncio
import json
import uuid
from datetime import datetime, timezone

import httpx
import pytest

from app import sse
from app.dependencias import Dependencias
from app.main import criar_app
from app.sse import Distribuidor, Intervalos, evento_da_mensagem, gerar_eventos
from tests.test_simulacao_unitario import EngineFalso, _Broker, _Linha, cliente

RAPIDO = Intervalos(consulta_s=0.05, vida_s=0.2, folga_s=0.3)


def estado(status, seq, resultado=None, erro=None, sintetico=False):
    return {"id": "x", "status": status, "seq": seq, "transicoes": [], "resultado": resultado,
            "erro": erro, "sintetico": sintetico}


RECEBIDA = estado("recebida", 1, sintetico=True)
RESULTADO = {"crescimento": [{"d": 1}], "solo": {}}


def ler_de(*estados):
    itens = list(estados)

    async def ler():
        return itens.pop(0) if len(itens) > 1 else itens[0]
    return ler


async def coletar(gen):
    return [p async for p in gen]


def corpo_evento(tipo, **payload):
    sid = str(uuid.uuid4())
    env = {"message_id": str(uuid.uuid4()), "type": tipo, "version": 1, "producer": "t",
           "occurred_at": datetime.now(timezone.utc).isoformat(), "correlation_id": "c",
           "causation_id": None, "payload": {"simulacao_id": sid, **payload}}
    return sid, json.dumps(env).encode()


async def test_acompanhar_ate_o_fim_e_formato_dos_eventos():
    fila = asyncio.Queue()
    for ev in [(2, "status", {"status": "clima_solicitado"}), (3, "status", {"status": "simulando"}),
               (4, "completed", RESULTADO)]:
        fila.put_nowait(ev)
    out = await coletar(gerar_eventos(RECEBIDA, fila, ler_de(RECEBIDA), 180, intervalos=RAPIDO))
    assert out == [
        'id: 1\nevent: status\ndata: {"status": "recebida"}\n\n',
        'id: 2\nevent: status\ndata: {"status": "clima_solicitado"}\n\n',
        'id: 3\nevent: status\ndata: {"status": "simulando"}\n\n',
        f"id: 4\nevent: completed\ndata: {json.dumps(RESULTADO)}\n\n",
    ]


async def test_eventos_antes_da_projecao_sintetico_id_1_e_depois_chegam():
    fila = asyncio.Queue()
    gen = gerar_eventos(RECEBIDA, fila, ler_de(RECEBIDA), 180, intervalos=RAPIDO)
    assert await gen.__anext__() == 'id: 1\nevent: status\ndata: {"status": "recebida"}\n\n'
    fila.put_nowait((2, "status", {"status": "clima_solicitado"}))
    assert (await gen.__anext__()).startswith("id: 2\nevent: status")
    await gen.aclose()


async def test_simulacao_ja_terminada_emite_e_fecha():
    out = await coletar(gerar_eventos(estado("concluida", 4, RESULTADO), asyncio.Queue(),
                                      ler_de(RECEBIDA), 180, intervalos=RAPIDO))
    assert len(out) == 1 and out[0].startswith("id: 4\nevent: completed")


async def test_falha_com_datas_ausentes_e_terminada():
    erro = {"error": "x", "motivo": "clima_indisponivel", "datas_ausentes": ["2025-01-01"]}
    out = await coletar(gerar_eventos(estado("falhou", 3, erro=erro), asyncio.Queue(),
                                      ler_de(RECEBIDA), 180, intervalos=RAPIDO))
    assert out[0].startswith("id: 3\nevent: failed") and "datas_ausentes" in out[0]


async def test_reconexao_nao_repete_eventos_anteriores():
    fila = asyncio.Queue()
    for ev in [(2, "status", {"status": "clima_solicitado"}), (3, "status", {"status": "simulando"}),
               (3, "status", {"status": "simulando"}), (4, "completed", RESULTADO)]:
        fila.put_nowait(ev)
    out = await coletar(gerar_eventos(estado("simulando", 3), fila, ler_de(estado("simulando", 3)),
                                      180, ultimo_id=2, intervalos=RAPIDO))
    assert [p.split("\n")[0] for p in out] == ["id: 3", "id: 4"]  # sem 1, 2 e sem o 3 repetido


async def test_evento_atrasado_e_descartado():
    fila = asyncio.Queue()
    fila.put_nowait((3, "status", {"status": "simulando"}))
    fila.put_nowait((2, "status", {"status": "clima_solicitado"}))
    fila.put_nowait((4, "completed", RESULTADO))
    out = await coletar(gerar_eventos(estado("clima_solicitado", 2), fila, ler_de(estado("clima_solicitado", 2)),
                                      180, ultimo_id=2, intervalos=RAPIDO))
    assert [p.split("\n")[0] for p in out] == ["id: 3", "id: 4"]


async def test_consulta_de_seguranca_recupera_evento_perdido():
    out = await coletar(gerar_eventos(estado("simulando", 3), asyncio.Queue(),
                                      ler_de(estado("simulando", 3), estado("concluida", 4, RESULTADO)),
                                      180, intervalos=RAPIDO))
    assert [p.split("\n")[0] for p in out] == ["id: 3", "id: 4"]


async def test_comentario_de_vida():
    gen = gerar_eventos(estado("simulando", 3), asyncio.Queue(), ler_de(estado("simulando", 3)), 180,
                        intervalos=Intervalos(consulta_s=10, vida_s=0.05, folga_s=1))
    await gen.__anext__()
    assert await gen.__anext__() == ": vida\n\n"
    await gen.aclose()


async def test_prazo_sem_resposta_fecha_com_failed_sintetico_no_seq_seguinte():
    out = await coletar(gerar_eventos(RECEBIDA, asyncio.Queue(), ler_de(RECEBIDA), 0.1,
                                      intervalos=Intervalos(consulta_s=0.03, vida_s=10, folga_s=0.1)))
    assert out[0].startswith("id: 1\n")
    assert out[-1].startswith("id: 2\nevent: failed") and "tempo_esgotado" in out[-1]


async def test_recibo_vencido_na_leitura_inicial_vira_failed_sintetico():
    venc = estado("falhou", None, erro={"error": "x", "motivo": "tempo_esgotado"}, sintetico=True)
    out = await coletar(gerar_eventos(venc, asyncio.Queue(), ler_de(venc), 180, ultimo_id=2, intervalos=RAPIDO))
    assert out[0].startswith("id: 3\nevent: failed")


# --- distribuição e conversão de mensagens ------------------------------------------------------

def test_mensagens_viram_eventos():
    sid, c = corpo_evento("simulation.status_changed", status="simulando", seq=3)
    assert evento_da_mensagem(c) == (sid, (3, "status", {"status": "simulando"}))
    sid, c = corpo_evento("simulation.completed", seq=4, resultado=RESULTADO)
    assert evento_da_mensagem(c) == (sid, (4, "completed", RESULTADO))
    sid, c = corpo_evento("simulation.failed", seq=4, motivo="clima_indisponivel", error="e",
                          datas_ausentes=["2025-01-02"])
    assert evento_da_mensagem(c)[1] == (4, "failed", {"error": "e", "motivo": "clima_indisponivel",
                                                       "datas_ausentes": ["2025-01-02"]})
    _, c = corpo_evento("simulation.failed", seq=4, motivo="erro_interno", error="e")
    assert "datas_ausentes" not in evento_da_mensagem(c)[1][2]
    assert evento_da_mensagem(b"lixo") is None


async def test_distribuidor_entrega_so_ao_id_certo():
    d = Distribuidor()
    a, b = d.assinar("a"), d.assinar("b")
    d.distribuir("a", (2, "status", {}))
    assert a.qsize() == 1 and b.qsize() == 0
    d.cancelar("a", a)
    d.distribuir("a", (3, "status", {}))
    assert a.qsize() == 1


# --- rota --------------------------------------------------------------------------------------

def app_com(engine):
    return criar_app(Dependencias(engine, _Broker()))


async def test_sse_de_simulacao_desconhecida_e_404_sem_stream():
    app = app_com(EngineFalso())
    async with cliente(app) as c:
        r = await c.get(f"/api/simulations/{uuid.uuid4()}/events")
    assert r.status_code == 404 and r.json() == {"error": "Simulação não encontrada"}
    assert app.state.deps.sse._filas == {}


async def test_rota_simulacao_ja_concluida_fecha_com_evento_final():
    eng = EngineFalso(projecao=_Linha(status="concluida", seq=4, transicoes=[], resultado=RESULTADO, erro=None))
    async with cliente(app_com(eng)) as c:
        r = await c.get(f"/api/simulations/{uuid.uuid4()}/events")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.text.startswith("id: 4\nevent: completed")


async def test_rota_recebida_sintetica_e_last_event_id():
    eng = EngineFalso(recibo=_Linha(criado_em=datetime.now(timezone.utc), vigente=False, restante_s=-1.0))  # vencido: failed
    async with cliente(app_com(eng)) as c:
        r = await c.get(f"/api/simulations/{uuid.uuid4()}/events", headers={"Last-Event-ID": "2"})
    assert r.text.startswith("id: 3\nevent: failed") and "tempo_esgotado" in r.text


async def test_prazo_vem_do_recibo_e_reconexao_nao_o_estende():
    # recibo diz que faltam 0,2 s; timeout_s grande não pode estender o prazo
    est = {**RECEBIDA, "restante_s": 0.2}
    t = [0.0]
    out = []
    gen = gerar_eventos(est, asyncio.Queue(), ler_de(est), 180, relogio=lambda: t[0],
                        intervalos=Intervalos(consulta_s=1000, vida_s=1000, folga_s=30))
    out.append(await gen.__anext__())  # id 1
    t[0] = 0.19
    # ainda dentro do prazo: nada além do que já saiu; ao passar de 0,2 s fecha com failed no seq seguinte
    t[0] = 0.21
    out.append(await gen.__anext__())
    assert out[0].startswith("id: 1\n") and out[1].startswith("id: 2\nevent: failed") and "tempo_esgotado" in out[1]
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()


async def test_sem_recibo_prazo_parte_da_abertura():
    est = {**RECEBIDA, "restante_s": None}
    out = await coletar(gerar_eventos(est, asyncio.Queue(), ler_de(est), 0.1,
                                      intervalos=Intervalos(consulta_s=0.03, vida_s=10, folga_s=0.1)))
    assert out[-1].startswith("id: 2\nevent: failed")


# --- patches da revisão ----------------------------------------------------------------------

async def test_reconexao_com_last_event_id_igual_ao_seq_final_fecha_sem_emitir():
    final = {**estado("concluida", 4, RESULTADO), "restante_s": 200.0}
    out = await coletar(gerar_eventos(final, asyncio.Queue(), ler_de(final), 180, ultimo_id=4, intervalos=RAPIDO))
    assert out == []


async def test_final_lido_na_consulta_com_seq_ja_enviado_fecha_sem_falso_tempo_esgotado():
    final = estado("concluida", 3, RESULTADO)
    out = await coletar(gerar_eventos(estado("simulando", 3), asyncio.Queue(), ler_de(final), 180,
                                      ultimo_id=3, intervalos=RAPIDO))
    assert out == []


async def test_pedido_vencido_na_fila_recebida_sintetico_id_1_e_failed_2():
    fila = asyncio.Queue()
    fila.put_nowait((2, "failed", {"error": "x", "motivo": "tempo_esgotado"}))
    out = await coletar(gerar_eventos(RECEBIDA, fila, ler_de(RECEBIDA), 180, intervalos=RAPIDO))
    assert [p.split("\n")[0] for p in out] == ["id: 1", "id: 2"] and out[1].split("\n")[1] == "event: failed"


async def test_datas_ausentes_so_em_clima_indisponivel():
    from app.simulacao import corpo_estado
    erro = {"error": "x", "motivo": "erro_interno", "datas_ausentes": []}
    est = estado("falhou", 3, erro=erro)
    assert "datas_ausentes" not in corpo_estado(est)["erro"]
    out = await coletar(gerar_eventos(est, asyncio.Queue(), ler_de(est), 180, intervalos=RAPIDO))
    assert "datas_ausentes" not in out[0]
    ok = {"error": "x", "motivo": "clima_indisponivel", "datas_ausentes": ["2025-01-01"]}
    assert corpo_estado(estado("falhou", 3, erro=ok))["erro"] == ok


async def test_falha_de_leitura_no_meio_do_stream_nao_derruba():
    chamadas = []

    async def ler():
        chamadas.append(1)
        if len(chamadas) == 1:
            raise ConnectionError("banco")
        return estado("concluida", 4, RESULTADO)
    out = await coletar(gerar_eventos(estado("simulando", 3), asyncio.Queue(), ler, 180, intervalos=RAPIDO))
    assert len(chamadas) >= 2 and out[-1].startswith("id: 4\nevent: completed")


async def test_teto_de_assinantes_e_503_e_nao_deixa_fila_orfa(monkeypatch):
    monkeypatch.setenv("SIMULATION_SSE_MAX_CONEXOES", "1")
    app = app_com(EngineFalso())
    app.state.deps.sse.assinar("ocupado")
    async with cliente(app) as c:
        r = await c.get(f"/api/simulations/{uuid.uuid4()}/events")
    assert r.status_code == 503 and "error" in r.json()
    assert app.state.deps.sse.total() == 1
    with pytest.raises(sse.LimiteConexoes):
        app.state.deps.sse.assinar("outro")


async def test_desconexao_antes_da_primeira_iteracao_nao_deixa_fila_orfa():
    eng = EngineFalso(recibo=_Linha(criado_em=datetime.now(timezone.utc), vigente=True, restante_s=100.0))
    app = app_com(eng)
    sid = str(uuid.uuid4())
    scope = {"type": "http", "http_version": "1.1", "method": "GET", "path": f"/api/simulations/{sid}/events",
             "raw_path": f"/api/simulations/{sid}/events".encode(), "query_string": b"", "headers": [],
             "scheme": "http", "server": ("t", 80), "client": ("c", 1), "root_path": ""}

    async def receive():
        return {"type": "http.disconnect"}

    async def send(msg):
        if msg["type"] == "http.response.start":
            raise OSError("cliente saiu")  # falha antes de qualquer iteração do corpo

    try:
        await app(scope, receive, send)
    except Exception:
        pass
    assert app.state.deps.sse.total() == 0


async def test_post_json_profundo_demais_e_400(outbox_falsa=None):
    app = app_com(EngineFalso())
    async with cliente(app) as c:
        r = await c.post("/api/simulations", content=b"[" * 100000 + b"]" * 100000)
    assert r.status_code == 400 and r.json() == {"error": "JSON inválido"}


def test_agua_percentual_nao_perde_precisao():
    from app.simulacao import validar_pedido
    from datetime import date
    p, _ = validar_pedido({"regiao": 60, "dt_i": "2024-10-15", "dt_f": "2025-03-15", "agua": 12.345678901234}, date(2026, 6, 10))
    assert p["agua"] == "12.345678901234"


async def test_conectar_broker_repetido_nao_registra_assinatura_de_novo(monkeypatch):
    from app import dependencias

    class B:
        def __init__(self):
            self.starts, self.subs = 0, 0

        async def connect(self):
            pass

        async def start(self):
            self.starts += 1
            if self.starts == 1:
                raise ConnectionError("x")

        def subscriber(self, *a, **k):
            self.subs += 1

    async def decl(b):
        pass

    async def sono(_):
        pass
    monkeypatch.setattr(dependencias, "declarar_topologia", decl)
    monkeypatch.setattr(dependencias.asyncio, "sleep", sono)
    b = B()
    await dependencias._conectar_broker(b, True)
    assert b.starts == 2 and b.subs == 0  # o registro acontece uma vez, em iniciar(), fora do laço
