"""Pedido e estado de simulação (spec api-gateway, design D4/D6).

`validar_pedido` é função pura (sem banco): mesmas regras e mensagens do `lambda_handler`
mais as três diferenças deliberadas de D4. `ler_estado` é reutilizável pelo SSE (tarefa 2.3).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from explant_shared.contratos import PayloadSimulationRun
from explant_shared.envelope import Envelope
from explant_shared.outbox import gravar_na_outbox

from . import config
from .clima import ConsultaIndisponivel, _estourou_tempo
from .sse import LimiteConexoes, gerar_eventos, limpar_erro

log = structlog.get_logger()

CULTURAS_VALIDAS = ["Maize", "Wheat", "Rice", "Cotton", "Potato", "Tomato", "Soybean"]
AGUA_NOMINAL = ("FC", "WP", "SAT")
AGUA_FORMATO = '"FC", "WP", "SAT" ou percentual de 0 a 100'
DATA_MINIMA = date(1981, 1, 1)
PERIODO_MAXIMO_DIAS = 400
BRASILIA = timezone(timedelta(hours=-3))


def carregar_regioes() -> list[int]:
    """Ids do catálogo (regions.json: na imagem ao lado de `app/`; no repositório em proj-lambda/)."""
    aqui = Path(__file__).resolve().parent.parent
    candidatos = [os.environ.get("REGIONS_JSON"), aqui / "regions.json",
                  aqui.parent.parent / "proj-lambda" / "regions.json"]
    for c in candidatos:
        if c and Path(c).is_file():
            with open(c, encoding="utf-8") as f:
                return [r["id"] for r in json.load(f)]
    raise FileNotFoundError("regions.json não encontrado")


REGIOES = carregar_regioes()
_SAL = secrets.token_bytes(16)  # sal do processo: o IP só existe em claro durante a requisição


class LimiteEmAndamento(Exception):
    """IP com simulações não finais demais (`SIMULATION_MAX_EM_ANDAMENTO_POR_IP`)."""


def hash_ip(ip: str) -> str:
    return hashlib.sha256(_SAL + ip.encode("utf-8", "replace")).hexdigest()


def hoje_brasilia() -> date:
    return datetime.now(BRASILIA).date()


def interpretar_agua(agua: Any):
    """Igual ao da Lambda: ('nominal', 'FC'), ('pct', float) ou None."""
    if isinstance(agua, bool):
        return None
    if isinstance(agua, str) and agua in AGUA_NOMINAL:
        return ("nominal", agua)
    if isinstance(agua, (int, float, str)):
        try:
            valor = float(agua)
        except ValueError:
            return None
        if valor == valor and 0 <= valor <= 100:
            return ("pct", valor)
    return None


def validar_pedido(corpo: Any, hoje: date | None = None) -> tuple[dict | None, dict | None]:
    """Devolve (pedido normalizado, None) ou (None, corpo do 400)."""
    hoje = hoje or hoje_brasilia()
    if not isinstance(corpo, dict):
        return None, {"error": "JSON inválido"}
    regiao = corpo.get("regiao")
    dt_i, dt_f = corpo.get("dt_i"), corpo.get("dt_f")
    daily = corpo.get("daily", True)
    agua = corpo.get("agua", "FC")
    crop = corpo.get("crop", "Maize")

    if regiao is None:
        return None, {"error": 'Parâmetro "regiao" é obrigatório', "regioes_validas": REGIOES}
    if isinstance(regiao, bool) or not isinstance(regiao, int):
        return None, {"error": 'Parâmetro "regiao" deve ser um número inteiro', "regioes_validas": REGIOES}
    if regiao not in REGIOES:
        return None, {"error": f"Região {regiao} não existe", "regioes_validas": REGIOES}
    if not dt_i or not dt_f:
        return None, {"error": 'Parâmetros "dt_i" e "dt_f" são obrigatórios', "formato": "YYYY-MM-DD"}
    if not isinstance(dt_i, str) or not isinstance(dt_f, str):
        return None, {"error": 'Parâmetros "dt_i" e "dt_f" devem ser texto', "formato": "YYYY-MM-DD"}
    try:
        data_i = datetime.strptime(dt_i, "%Y-%m-%d").date()
        data_f = datetime.strptime(dt_f, "%Y-%m-%d").date()
    except ValueError:
        return None, {"error": "Formato de data inválido. Use YYYY-MM-DD"}
    if data_f <= data_i:
        return None, {"error": '"dt_f" deve ser posterior a "dt_i"'}
    if not isinstance(daily, bool):
        return None, {"error": '"daily" deve ser booleano (true ou false)'}
    if not isinstance(crop, str) or crop not in CULTURAS_VALIDAS:
        return None, {"error": "Cultura não suportada", "culturas_validas": CULTURAS_VALIDAS}
    interpretada = interpretar_agua(agua)
    if interpretada is None:
        return None, {"error": 'Valor de "agua" inválido', "formato": AGUA_FORMATO}
    # diferenças de D4: limites do contrato de clima
    if data_i < DATA_MINIMA:
        return None, {"error": '"dt_i" deve ser a partir de 1981-01-01'}
    if data_f >= hoje:
        return None, {"error": '"dt_f" deve ser anterior a hoje (horário de Brasília)'}
    if (data_f - data_i).days + 1 > PERIODO_MAXIMO_DIAS:
        return None, {"error": f"O período deve ter no máximo {PERIODO_MAXIMO_DIAS} dias"}

    agua_norm = interpretada[1] if interpretada[0] == "nominal" else format(interpretada[1], ".15g")
    return {"regiao": regiao, "dt_i": data_i, "dt_f": data_f, "daily": daily,
            "agua": agua_norm, "crop": crop}, None


async def registrar_pedido(engine, pedido: dict, correlation_id: str | None, ip_hash: str | None = None,
                           limite: int | None = None) -> str:
    """Recibo + outbox `simulation.run` na mesma transação. Devolve o id.

    Com `ip_hash`, levanta `LimiteEmAndamento` (sem gravar nada) se o IP já tem `limite` simulações
    não finais dentro do prazo do recibo. Dois pedidos simultâneos podem passar juntos por um (aceito, D4).
    """
    sim_id = uuid.uuid4()
    payload = PayloadSimulationRun(simulacao_id=sim_id, **pedido).model_dump(mode="json")
    env = Envelope.criar("simulation.run", payload, config.SERVICO, correlation_id=correlation_id)
    limite = config.max_em_andamento_por_ip() if limite is None else limite
    async with engine.begin() as con:
        if ip_hash is not None:
            em_andamento = (await con.execute(text(
                f"SELECT count(*) FROM {config.TABELA_PEDIDO} p WHERE p.ip_hash = :h "
                "AND now() < p.criado_em + make_interval(secs => :s) "
                f"AND NOT EXISTS (SELECT 1 FROM {config.TABELA_SIMULACAO} l WHERE l.id = p.id "
                "AND l.status IN ('concluida', 'falhou'))"),
                {"h": ip_hash, "s": config.saga_timeout_s() + config.FOLGA_SAGA_S})).scalar()
            if (em_andamento or 0) >= limite:
                raise LimiteEmAndamento
        await con.execute(text(f"INSERT INTO {config.TABELA_PEDIDO} (id, ip_hash) VALUES (CAST(:id AS uuid), :h)"),
                          {"id": str(sim_id), "h": ip_hash})
        await gravar_na_outbox(con, env, config.EXCHANGE_COMMANDS, "simulation.run", config.SCHEMA)
    return str(sim_id)


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime) else v


async def ler_estado(engine, sim_id: str, timeout_s: float | None = None) -> dict | None:
    """Leitura em quatro passos (D4); reutilizada pelo SSE. None = desconhecida (404).

    Devolve {"id", "status", "seq", "transicoes", "resultado", "erro", "sintetico", "restante_s"}.
    """
    timeout_s = config.saga_timeout_s() if timeout_s is None else timeout_s
    try:
        async with engine.begin() as con:
            await con.execute(text("SET TRANSACTION READ ONLY"))
            await con.execute(text(f"SET LOCAL statement_timeout = '{config.STATEMENT_TIMEOUT}'"))
            row, recibo = await _consultar(con, sim_id, timeout_s)
    except DBAPIError as exc:
        if _estourou_tempo(exc):
            log.warning("consulta_estourou_tempo", simulacao_id=sim_id)
            raise ConsultaIndisponivel from exc
        raise
    return _montar_estado(sim_id, row, recibo)


async def _consultar(con, sim_id: str, timeout_s: float):
    row = (await con.execute(text(
        "SELECT status, seq, transicoes, resultado, erro FROM " + config.TABELA_SIMULACAO
        + " WHERE id = CAST(:id AS uuid)"), {"id": sim_id})).fetchone()
    recibo = None
    if row is None or row.status not in ("concluida", "falhou"):
        recibo = (await con.execute(text(
            "SELECT criado_em, (now() < criado_em + make_interval(secs => :s)) AS vigente, "
            "EXTRACT(EPOCH FROM (criado_em + make_interval(secs => :s) - now())) AS restante_s FROM "
            + config.TABELA_PEDIDO + " WHERE id = CAST(:id AS uuid)"),
            {"id": sim_id, "s": timeout_s + config.FOLGA_SAGA_S})).fetchone()
    return row, recibo


def _montar_estado(sim_id: str, row, recibo) -> dict | None:
    # segundos até criado_em + timeout + 30 s (o mesmo prazo do passo 3); None sem recibo
    restante = float(recibo.restante_s) if recibo is not None and recibo.restante_s is not None else None
    if row is not None:
        return {"id": sim_id, "status": row.status, "seq": row.seq, "transicoes": row.transicoes or [],
                "resultado": row.resultado, "erro": row.erro, "sintetico": False, "restante_s": restante}
    if recibo is None:
        return None
    instante = _iso(recibo.criado_em)
    if recibo.vigente:
        return {"id": sim_id, "status": "recebida", "seq": 1,
                "transicoes": [{"seq": 1, "status": "recebida", "instante": instante}],
                "resultado": None, "erro": None, "sintetico": True, "restante_s": restante}
    return {"id": sim_id, "status": "falhou", "seq": None,
            "transicoes": [{"seq": 1, "status": "recebida", "instante": instante}],
            "resultado": None,
            "erro": {"error": "Simulação não respondeu a tempo", "motivo": "tempo_esgotado"},
            "sintetico": True, "restante_s": restante}


def corpo_estado(estado: dict) -> dict:
    return {"id": estado["id"], "status": estado["status"], "transicoes": estado["transicoes"],
            "resultado": estado["resultado"], "erro": limpar_erro(estado["erro"])}


async def limpar_recibos(sessionmaker, dias: int = 7) -> int:
    """Retenção de 7 dias do recibo (D6)."""
    async with sessionmaker.begin() as sessao:
        r = await sessao.execute(
            text(f"DELETE FROM {config.TABELA_PEDIDO} WHERE criado_em < now() - make_interval(days => :dias)"),
            {"dias": dias})
        return r.rowcount


class _Stream(StreamingResponse):
    def __init__(self, ao_fim, *a, **k):
        super().__init__(*a, **k)
        self._ao_fim = ao_fim

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._ao_fim()  # idempotente


def registrar(app: FastAPI, erro: Callable) -> None:
    def cid(request: Request) -> str | None:
        return request.scope.get("state", {}).get("correlation_id")

    @app.post("/api/simulations", status_code=202)
    async def pedir(request: Request):
        try:
            corpo = json.loads(await request.body())
        except (ValueError, RecursionError):
            return erro(400, "JSON inválido", cid(request))
        pedido, falha = validar_pedido(corpo)
        if falha is not None:
            resp = JSONResponse(falha, status_code=400)
            if cid(request):
                resp.headers["X-Correlation-Id"] = cid(request)
            return resp
        ip = request.headers.get("x-real-ip") or (request.client.host if request.client else None)
        try:
            sim_id = await registrar_pedido(request.app.state.deps.engine, pedido, cid(request),
                                            hash_ip(ip) if ip else None)
        except LimiteEmAndamento:
            return erro(429, "Muitas simulações em andamento", cid(request))
        return JSONResponse({"id": sim_id, "status": "recebida", "eventos": f"/api/simulations/{sim_id}/events"},
                            status_code=202)

    @app.get("/api/simulations/{sim_id}")
    async def estado(sim_id: str, request: Request):
        try:
            sim_id = str(uuid.UUID(sim_id))
        except ValueError:
            return erro(404, "Simulação não encontrada", cid(request))
        e = await ler_estado(request.app.state.deps.engine, sim_id)
        if e is None:
            return erro(404, "Simulação não encontrada", cid(request))
        return corpo_estado(e)

    @app.get("/api/simulations/{sim_id}/events")
    async def eventos(sim_id: str, request: Request):
        try:
            sim_id = str(uuid.UUID(sim_id))
        except ValueError:
            return erro(404, "Simulação não encontrada", cid(request))
        deps = request.app.state.deps
        try:
            fila = deps.sse.assinar(sim_id)  # antes da leitura, para não perder evento entre as duas
        except LimiteConexoes:
            return erro(503, "Muitas conexões de acompanhamento abertas", cid(request))
        try:
            inicial = await ler_estado(deps.engine, sim_id)
        except BaseException:
            deps.sse.cancelar(sim_id, fila)
            raise
        if inicial is None:
            deps.sse.cancelar(sim_id, fila)
            return erro(404, "Simulação não encontrada", cid(request))
        try:
            ultimo = max(0, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            ultimo = 0

        async def corpo():
            try:
                async for pedaco in gerar_eventos(
                        inicial, fila, lambda: ler_estado(deps.engine, sim_id),
                        config.saga_timeout_s(), ultimo):
                    yield pedaco
            finally:
                deps.sse.cancelar(sim_id, fila)

        # a resposta cancela a assinatura mesmo se o cliente sair antes da primeira iteração do corpo
        return _Stream(lambda: deps.sse.cancelar(sim_id, fila), corpo(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
