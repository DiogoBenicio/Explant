"""Cenários da spec simulation-saga (tarefas 1.3 e 1.4) contra Postgres real e executor falso (sem AquaCrop).

Rodar (raiz do repositório, com o compose de pé; ver README/kb-services para as variáveis TESTE_*):
  EXPLANT_BUILD_TARGET=teste docker compose run --rm --build --no-deps -e TESTE_PG_DSN=... -e TESTE_AMQP_URL=... \
    explant-simulation-worker pytest tests/test_saga_integracao.py
"""
import asyncio
import uuid
from datetime import date, timedelta

import pytest
from faststream.rabbit import RabbitExchange
from sqlalchemy import text

from explant_shared import Envelope
from explant_shared.consumidor import Consumidor, iniciar
from explant_shared.topologia import EXCHANGE_EVENTS, Fila, parse_atrasos
from explant_simulation.config import Config
from explant_simulation.erros import ParametroInvalido
from explant_simulation.regioes import REGIOES
from explant_simulation.saga import Saga

from conftest import AMQP, ModeloFalso, Relogio, dia, falha_clima, ready, run  # noqa: F401

pytestmark = pytest.mark.integracao
CFG = Config(saga_timeout_s=180, concorrencia=2)


class Ctx:
    def __init__(self, sm, schema, modelo=None):
        self.sm, self.schema = sm, schema
        self.relogio = Relogio()
        self.modelo = modelo or ModeloFalso()
        self.saga = Saga(sm, CFG, self.modelo, schema=schema, agora=self.relogio)
        self.cmd = Consumidor(None, sm, schema, Fila("t.commands", "commands", ("simulation.run",)), self.saga.tratar_run)
        self.evt = Consumidor(None, sm, schema, Fila("t.events", "events", ("climate.*",)), self.saga.tratar_clima)

    async def entregar(self, consumidor, env) -> str:
        return await consumidor.tratar(env.para_json().encode())

    async def saida(self) -> list[Envelope]:
        async with self.sm() as s:
            r = await s.execute(text(f"SELECT envelope FROM {self.schema}.outbox ORDER BY id"))
            return [Envelope.model_validate(row.envelope) for row in r.all()]

    async def tipos(self, tipo) -> list[Envelope]:
        return [e for e in await self.saida() if e.type == tipo]

    async def sagas(self) -> list:
        async with self.sm() as s:
            return (await s.execute(text(f"SELECT * FROM {self.schema}.saga ORDER BY criado_em"))).all()


@pytest.fixture
def ctx(banco):
    return Ctx(*banco)


async def _pedir(ctx, **kw):
    env = run(**kw)
    await ctx.entregar(ctx.cmd, env)
    builds = await ctx.tipos("climate.series.build")
    build = next(b for b in builds if b.causation_id == str(env.message_id))
    return env, build


def _seqs(envs):
    return [(e.type, e.payload.get("status"), e.payload["seq"]) for e in envs if e.type != "climate.series.build"]


async def test_caminho_feliz(ctx):
    env, build = await _pedir(ctx)
    await ctx.entregar(ctx.evt, ready(build))
    assert _seqs(await ctx.saida()) == [
        ("simulation.status_changed", "recebida", 1), ("simulation.status_changed", "clima_solicitado", 2),
        ("simulation.status_changed", "simulando", 3), ("simulation.completed", None, 4)]
    [saga] = await ctx.sagas()
    assert saga.status == "concluida" and saga.seq == 4 and saga.resultado["solo"]["prod"] == 5.0
    assert ctx.modelo.chamadas == 1


async def test_regiao_resolvida(ctx):
    env, build = await _pedir(ctx, regiao=60, correlation_id="corr-x")
    r = REGIOES[60]
    assert build.payload == {"latitude": r["lat"], "longitude": r["lon"], "inicio": "2024-10-15", "fim": "2024-10-17"}
    assert build.correlation_id == "corr-x"


async def test_correlation_id_repetido_so_avanca_quem_gerou_a_resposta(ctx):
    _, b1 = await _pedir(ctx, correlation_id="igual")
    _, b2 = await _pedir(ctx, correlation_id="igual")
    await ctx.entregar(ctx.evt, ready(b2))
    estados = {str(s.comando_clima_id): s.status for s in await ctx.sagas()}
    assert estados[str(b1.message_id)] == "clima_solicitado"
    assert estados[str(b2.message_id)] == "concluida"
    assert ctx.modelo.chamadas == 1


async def test_clima_sem_saga_e_confirmado_sem_efeito(ctx):
    _, build = await _pedir(ctx)
    orfa = ready(build.model_copy(update={"message_id": uuid.uuid4()}))
    assert await ctx.entregar(ctx.evt, orfa) == "processada"
    assert ctx.modelo.chamadas == 0


async def test_clima_nao_responde_e_resposta_tardia(ctx):
    _, build = await _pedir(ctx)
    ctx.relogio.avancar(181)
    assert await ctx.saga.varrer() == 1
    [falha] = await ctx.tipos("simulation.failed")
    assert falha.payload["motivo"] == "tempo_esgotado" and falha.payload["seq"] == 3
    await ctx.entregar(ctx.evt, ready(build))  # resposta tardia
    [saga] = await ctx.sagas()
    assert saga.status == "falhou" and ctx.modelo.chamadas == 0
    assert await ctx.saga.varrer() == 0


async def test_pedido_vencido_na_fila_nao_pede_clima(ctx):
    antigo = run(ocorrido=ctx.relogio() - timedelta(seconds=200))
    await ctx.entregar(ctx.cmd, antigo)
    assert await ctx.tipos("climate.series.build") == []
    assert _seqs(await ctx.saida()) == [("simulation.status_changed", "recebida", 1), ("simulation.failed", None, 2)]
    [falha] = await ctx.tipos("simulation.failed")
    assert falha.payload["motivo"] == "tempo_esgotado"
    saga = (await ctx.sagas())[0]
    assert saga.status == "falhou" and saga.seq == 2


async def test_clima_indisponivel_repassa_datas(ctx):
    _, build = await _pedir(ctx)
    datas = [date(2024, 10, 16), date(2024, 10, 17)]
    await ctx.entregar(ctx.evt, falha_clima(build, "clima_indisponivel", datas))
    [falha] = await ctx.tipos("simulation.failed")
    assert falha.payload["motivo"] == "clima_indisponivel"
    assert falha.payload["datas_ausentes"] == ["2024-10-16", "2024-10-17"]
    assert ctx.modelo.chamadas == 0


async def test_clima_rejeita_parametros(ctx):
    _, build = await _pedir(ctx)
    await ctx.entregar(ctx.evt, falha_clima(build, "parametros_invalidos"))
    [falha] = await ctx.tipos("simulation.failed")
    assert falha.payload["motivo"] == "parametros_invalidos" and falha.payload["datas_ausentes"] == []


async def test_reentrega_do_pedido_cria_uma_saga_e_roda_o_modelo_uma_vez(ctx):
    env, build = await _pedir(ctx)
    assert await ctx.entregar(ctx.cmd, env) == "duplicata"
    pronto = ready(build)
    await ctx.entregar(ctx.evt, pronto)
    assert await ctx.entregar(ctx.evt, pronto) == "duplicata"
    assert len(await ctx.sagas()) == 1 and ctx.modelo.chamadas == 1
    assert len(await ctx.tipos("climate.series.build")) == 1


async def test_mesmo_simulacao_id_com_outro_message_id_nao_cria_segunda_saga(ctx):
    env, _ = await _pedir(ctx)
    outro = Envelope.criar("simulation.run", env.payload, "explant-gateway-api")
    await ctx.entregar(ctx.cmd, outro)
    assert len(await ctx.sagas()) == 1 and len(await ctx.tipos("climate.series.build")) == 1


async def test_simulando_ja_publicado_durante_o_modelo(banco):
    sm, schema = banco
    visto = {}

    async def durante(_):
        async with sm() as s:  # outra conexão: só enxerga o que já foi confirmado
            r = await s.execute(text(f"SELECT envelope->'payload'->>'status' AS st FROM {schema}.outbox "
                                     "WHERE envelope->>'type' = 'simulation.status_changed' ORDER BY id"))
            visto["status"] = [x.st for x in r.all()]
            visto["saga"] = (await s.execute(text(f"SELECT status FROM {schema}.saga"))).scalar()

    c = Ctx(sm, schema, ModeloFalso(durante=durante))
    _, build = await _pedir(c)
    await c.entregar(c.evt, ready(build))
    assert visto["status"] == ["recebida", "clima_solicitado", "simulando"] and visto["saga"] == "simulando"


@pytest.mark.parametrize("erro,motivo", [(RuntimeError("boom segredo"), "erro_interno"),
                                         (ParametroInvalido("agua inválida segredo"), "parametros_invalidos"),
                                         (ValueError("pandas segredo"), "erro_interno")])
async def test_excecao_no_modelo_sem_detalhe_no_evento(banco, erro, motivo):
    c = Ctx(*banco, ModeloFalso(erro=erro))
    _, build = await _pedir(c)
    await c.entregar(c.evt, ready(build))
    [falha] = await c.tipos("simulation.failed")
    assert falha.payload["motivo"] == motivo and "segredo" not in falha.para_json()
    assert (await c.sagas())[0].status == "falhou"
    assert not await c.tipos("simulation.completed")


async def test_resultado_descartado_se_a_saga_venceu_durante_o_modelo(banco):
    sm, schema = banco
    c = Ctx(sm, schema)

    async def durante(_):
        c.relogio.avancar(181)
        await c.saga.varrer()

    c.modelo.durante = durante
    _, build = await _pedir(c)
    await c.entregar(c.evt, ready(build))
    assert (await c.sagas())[0].status == "falhou"
    assert not await c.tipos("simulation.completed")
    assert [e.payload["motivo"] for e in await c.tipos("simulation.failed")] == ["tempo_esgotado"]


async def test_pico_de_pedidos_no_maximo_concorrencia_modelos(banco, broker):
    """10 respostas de clima de uma vez, prefetch = 2: nunca mais de 2 modelos ao mesmo tempo, todas terminam."""
    sm, schema = banco
    atual = {"n": 0, "max": 0}

    async def durante(_):
        atual["n"] += 1
        atual["max"] = max(atual["max"], atual["n"])
        await asyncio.sleep(0.2)
        atual["n"] -= 1

    c = Ctx(sm, schema, ModeloFalso(durante=durante))
    builds = [(await _pedir(c))[1] for _ in range(10)]
    fila = Fila(f"t.{uuid.uuid4().hex[:8]}.events", "events", ("teste.*",), tuple(parse_atrasos("1s,2s,3s")))
    await iniciar(broker, Consumidor(broker, sm, schema, fila, c.saga.tratar_clima, prefetch=CFG.concorrencia))
    for b in builds:
        await broker.publish(ready(b).para_json().encode(), exchange=RabbitExchange(EXCHANGE_EVENTS, durable=True),
                             routing_key="teste.ready", persist=True)
    for _ in range(300):
        if sum(s.status == "concluida" for s in await c.sagas()) == 10:
            break
        await asyncio.sleep(0.1)
    assert sum(s.status == "concluida" for s in await c.sagas()) == 10
    assert atual["max"] == 2


async def test_modelo_termina_depois_do_prazo_e_antes_da_varredura(banco):
    c = Ctx(*banco)

    async def durante(_):
        c.relogio.avancar(181)  # vence sem a varredura rodar

    c.modelo.durante = durante
    _, build = await _pedir(c)
    await c.entregar(c.evt, ready(build))
    assert (await c.sagas())[0].status == "simulando"
    assert not await c.tipos("simulation.completed")
    assert await c.saga.varrer() == 1
    [falha] = await c.tipos("simulation.failed")
    assert falha.payload["motivo"] == "tempo_esgotado" and falha.payload["seq"] == 4
