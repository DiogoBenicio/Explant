"""Middleware ASGI: correlation_id por requisição (cabeçalho X-Correlation-Id) e log de acesso."""
import re
import time
import uuid

import structlog
from structlog.contextvars import bound_contextvars

CABECALHO = b"x-correlation-id"
_VALIDO = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
log = structlog.get_logger()


def id_correlacao(scope) -> str:
    """Aceita o id do cliente só se for curto e seguro (evita injeção em logs); senão gera um."""
    for nome, valor in scope.get("headers", []):
        if nome == CABECALHO:
            texto = valor.decode("latin-1")
            if _VALIDO.match(texto):
                return texto
    return str(uuid.uuid4())


class Correlacao:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        cid = id_correlacao(scope)
        scope.setdefault("state", {})["correlation_id"] = cid
        inicio = time.monotonic()
        status = {"v": 0}

        async def enviar(msg):
            if msg["type"] == "http.response.start":
                status["v"] = msg["status"]
                msg = {**msg, "headers": [*msg.get("headers", []), (CABECALHO, cid.encode())]}
            await send(msg)

        with bound_contextvars(correlation_id=cid):
            try:
                await self.app(scope, receive, enviar)
            finally:
                log.info(
                    "requisicao",
                    metodo=scope["method"],
                    caminho=scope["path"],
                    status=status["v"],
                    duracao_ms=round((time.monotonic() - inicio) * 1000),
                )
