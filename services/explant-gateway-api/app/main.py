"""explant-gateway-api: único serviço HTTP de negócio (spec api-gateway)."""
import asyncio
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from explant_shared.envelope import Envelope
from explant_shared.logs import configurar_logs
from explant_shared.outbox import gravar_na_outbox

from . import clima, config, simulacao
from .correlacao import Correlacao
from .dependencias import Dependencias, encerrar, iniciar

log = structlog.get_logger()

_MENSAGENS_HTTP = {
    404: "Rota não encontrada",
    405: "Método não permitido",
}


def _erro(status: int, mensagem: str, cid: str | None = None) -> JSONResponse:
    resp = JSONResponse({"error": mensagem}, status_code=status)
    if cid:
        resp.headers["X-Correlation-Id"] = cid
    return resp


async def _banco_ok(engine) -> bool:
    try:
        async def _q():
            async with engine.connect() as con:
                await con.execute(text("SELECT 1"))
        await asyncio.wait_for(_q(), timeout=2)
        return True
    except Exception:
        return False


async def _broker_ok(broker) -> bool:
    try:
        return bool(await asyncio.wait_for(broker.ping(timeout=2), timeout=3))
    except Exception:
        return False


def criar_app(deps: Dependencias | None = None, teste_sse: bool | None = None,
              api_docs: bool | None = None) -> FastAPI:
    """Cria o app. `deps` injeta dependências prontas (testes); sem ele, o lifespan as cria do ambiente."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configurar_logs(config.SERVICO, os.environ.get("LOG_LEVEL", "INFO"))
        proprias = deps is None
        if proprias:
            app.state.deps = await iniciar()
        try:
            yield
        finally:
            if proprias:
                await encerrar(app.state.deps)

    docs = api_docs if api_docs is not None else config.api_docs_ativo()
    app = FastAPI(
        title=config.SERVICO, lifespan=lifespan, redoc_url=None,
        docs_url="/api/docs" if docs else None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    if deps is not None:
        app.state.deps = deps
    app.add_middleware(Correlacao)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        msg = _MENSAGENS_HTTP.get(exc.status_code, "Requisição não atendida")
        return _erro(exc.status_code, msg, request.scope.get("state", {}).get("correlation_id"))

    @app.exception_handler(RequestValidationError)
    async def _validacao(request: Request, exc: RequestValidationError):
        return _erro(422, "Requisição inválida", request.scope.get("state", {}).get("correlation_id"))

    @app.exception_handler(Exception)
    async def _inesperada(request: Request, exc: Exception):
        cid = request.scope.get("state", {}).get("correlation_id")
        # o detalhe fica só no log (kb-security: nunca devolver stack trace)
        log.error("falha_inesperada", correlation_id=cid, caminho=request.url.path, exc_info=exc)
        return _erro(500, "Erro interno do servidor", cid)

    clima.registrar(app, _erro)
    simulacao.registrar(app, _erro)

    @app.get("/api/health")
    async def health(request: Request):
        d: Dependencias = request.app.state.deps
        banco, broker = await asyncio.gather(_banco_ok(d.engine), _broker_ok(d.broker))
        dep = {"broker": "ok" if broker else "indisponivel", "database": "ok" if banco else "indisponivel"}
        ok = broker and banco
        return JSONResponse(
            {"status": "ok" if ok else "indisponivel", "dependencias": dep},
            status_code=200 if ok else 503,
        )

    @app.post("/api/health/pipeline")
    async def pipeline(request: Request):
        d: Dependencias = request.app.state.deps
        cid = request.scope["state"]["correlation_id"]
        env = Envelope.criar(
            "pipeline.ping", {"sequencia": 0}, config.SERVICO, correlation_id=cid
        )
        async with d.engine.begin() as con:
            await gravar_na_outbox(con, env, config.EXCHANGE_EVENTS, "pipeline.ping", config.SCHEMA)
        consulta = text(
            "SELECT EXTRACT(EPOCH FROM (projetado_em - occurred_at)) * 1000 "
            f"FROM {config.TABELA_PINGS} WHERE message_id = CAST(:id AS uuid)"
        )
        limite = time.monotonic() + config.ESPERA_PIPELINE_S
        while time.monotonic() < limite:
            async with d.engine.connect() as con:
                atraso = (await con.execute(consulta, {"id": str(env.message_id)})).scalar()
            if atraso is not None:
                return {"status": "ok", "atraso_ms": max(0, round(float(atraso)))}
            await asyncio.sleep(config.SONDA_PIPELINE_S)
        log.warning("pipeline_sem_confirmacao", message_id=str(env.message_id))
        return _erro(504, "Projeção não confirmou em 10 s", cid)

    if teste_sse if teste_sse is not None else config.teste_sse_ativo():

        @app.get("/api/teste/eco/events")
        async def eco():
            async def eventos():
                fim = time.monotonic() + 14 * 60  # abaixo do proxy_read_timeout de 15 min
                n = 0
                while time.monotonic() < fim:
                    agora = datetime.now(timezone.utc).isoformat()
                    yield f'id: {n}\nevent: eco\ndata: {{"n": {n}, "emitido_em": "{agora}"}}\n\n'
                    n += 1
                    await asyncio.sleep(1)

            return StreamingResponse(
                eventos(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

    return app


app = criar_app()
