"""Cliente HTTP (GET e POST) limitado por host (design D2 da change add-weather-ingestion-alerta-rio).

Um `httpx.AsyncClient` e um `aiolimiter.AsyncLimiter` por host; retentativas com `tenacity`
(3 tentativas, exponencial com jitter) só em 429, 500, 502, 503, 504, timeout e erro de rede; `Retry-After`
bloqueia o host até o instante indicado. Nunca registra query string, URL completa nem cabeçalhos.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
import structlog
from aiolimiter import AsyncLimiter
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_random_exponential

from app.fontes.base import MAX_BYTES_PADRAO as MAX_BYTES  # noqa: F401 - reexportado (única definição em base)
from app.fontes.base import CorpoGrande, ErroAutenticacao, ErroFonte

log = structlog.get_logger("explant.weather.http")

# httpx/httpcore logam a URL completa em INFO/DEBUG; credencial no caminho ou na query vazaria.
# O ClienteHttp registra só host, status e duração (_registrar).
for _nome in ("httpx", "httpcore"):
    logging.getLogger(_nome).setLevel(logging.WARNING)

TIMEOUT_S = 60.0
PRAZO_TOTAL_S = 90.0  # teto da requisição inteira (conexão + corpo), além do timeout por fase
MAX_BYTES_LIMITE = 50 * 1024 * 1024  # maior `max_bytes` aceito por cliente
STATUS_RETENTAVEIS = frozenset({429, 500, 502, 503, 504})
TENTATIVAS = 3
RETRY_AFTER_MAX_S = 3600.0  # teto defensivo: origem não trava o host por mais que isso


class _Transitorio(Exception):
    """Falha que merece nova tentativa (uso interno)."""

    def __init__(self, motivo: str):
        super().__init__(motivo)
        self.motivo = motivo


def interpretar_retry_after(valor: str | None, agora: float) -> float | None:
    """Segundos de espera de um `Retry-After` (inteiro ou data HTTP); None se ausente/inválido."""
    if not valor:
        return None
    valor = valor.strip()
    try:
        segundos = float(valor)
    except ValueError:
        try:
            segundos = parsedate_to_datetime(valor).timestamp() - agora
        except (TypeError, ValueError):
            return None
    if not math.isfinite(segundos):
        return None
    return min(max(segundos, 0.0), RETRY_AFTER_MAX_S)


class _Limite:
    """Limitador e bloqueio por netloc, compartilhados por todos os clientes (fontes no mesmo host)."""

    def __init__(self, rate_por_s: float):
        self.rate_por_s = rate_por_s
        # 1 requisição por 1/rate s, sem rajada: nenhuma janela de 1 s excede `rate_por_s`.
        self.limitador = AsyncLimiter(1, 1.0 / rate_por_s)
        self.bloqueado_ate = 0.0


_LIMITES: dict[str, _Limite] = {}


def _limite(netloc: str, rate_por_s: float) -> _Limite:
    """Taxa efetiva do host = a menor entre as fontes que o usam."""
    lim = _LIMITES.get(netloc)
    if lim is None:
        lim = _LIMITES[netloc] = _Limite(rate_por_s)
    elif rate_por_s < lim.rate_por_s:
        lim.rate_por_s = rate_por_s
        lim.limitador = AsyncLimiter(1, 1.0 / rate_por_s)
    return lim


def reiniciar_limites() -> None:
    """Esvazia o registro de hosts (uso em testes)."""
    _LIMITES.clear()


class _Host:
    def __init__(self, host: str, rate_por_s: float, transport: httpx.AsyncBaseTransport | None):
        self.host = host
        self._limite = _limite(host, rate_por_s)
        self.cliente = httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport)

    @property
    def limitador(self) -> AsyncLimiter:
        return self._limite.limitador

    @property
    def bloqueado_ate(self) -> float:
        return self._limite.bloqueado_ate

    @bloqueado_ate.setter
    def bloqueado_ate(self, v: float) -> None:
        self._limite.bloqueado_ate = v


class ClienteHttp:
    """`relogio` devolve segundos epoch (time.time); `dormir` é o sleep assíncrono (ambos injetáveis)."""

    def __init__(
        self,
        fonte: str,
        rate_por_s: float = 1.0,
        *,
        relogio: Callable[[], float] = time.time,
        dormir: Callable[[float], Awaitable[None]] = asyncio.sleep,
        transport: httpx.AsyncBaseTransport | None = None,
        tentativas: int = TENTATIVAS,
        max_bytes: int = MAX_BYTES,
    ):
        if rate_por_s <= 0:
            raise ValueError("rate_por_s deve ser > 0")
        if not 0 < max_bytes <= MAX_BYTES_LIMITE:
            raise ValueError(f"max_bytes deve estar entre 1 e {MAX_BYTES_LIMITE}")
        self.max_bytes = max_bytes
        self.fonte = fonte
        self.rate_por_s = rate_por_s
        self._relogio = relogio
        self._dormir = dormir
        self._transport = transport
        self._tentativas = tentativas
        self._hosts: dict[str, _Host] = {}

    def _host(self, url: str) -> _Host:
        nome = urlsplit(url).netloc.lower()
        if nome not in self._hosts:
            self._hosts[nome] = _Host(nome, self.rate_por_s, self._transport)
        return self._hosts[nome]

    async def fechar(self) -> None:
        for h in self._hosts.values():
            await h.cliente.aclose()
        self._hosts.clear()

    async def __aenter__(self) -> "ClienteHttp":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.fechar()

    async def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """GET com limite, bloqueio por Retry-After e retentativas. Levanta ErroFonte/ErroAutenticacao."""
        return await self._requisitar("GET", url, params=params, headers=headers)

    async def post(
        self,
        url: str,
        *,
        json: Any = None,
        data: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """POST com o mesmo limite por host, retentativas, 401/403 e teto de corpo do GET. Sem cache."""
        return await self._requisitar("POST", url, params=params, headers=headers, json=json, data=data)

    async def _requisitar(self, metodo: str, url: str, **kw: Any) -> httpx.Response:
        host = self._host(url)
        retentador = AsyncRetrying(
            stop=stop_after_attempt(self._tentativas),
            wait=wait_random_exponential(multiplier=1, max=30),
            retry=retry_if_exception_type(_Transitorio),
            sleep=self._dormir,
            reraise=True,
        )
        try:
            async for tentativa in retentador:
                with tentativa:
                    return await self._uma_vez(host, metodo, url, kw)
        except _Transitorio as e:
            raise ErroFonte(f"{self.fonte}: {host.host} falhou após {self._tentativas} tentativas ({e.motivo})") from None
        raise ErroFonte(f"{self.fonte}: {host.host} sem resposta")  # inalcançável

    async def _uma_vez(self, host: _Host, metodo: str, url: str, kw: dict[str, Any]) -> httpx.Response:
        espera = host.bloqueado_ate - self._relogio()
        if espera > 0:
            await self._dormir(espera)
        async with host.limitador:
            inicio = self._relogio()
            t0 = time.perf_counter()
            try:
                resp = await asyncio.wait_for(self._baixar(host, metodo, url, kw), PRAZO_TOTAL_S)
            except (httpx.TimeoutException, httpx.TransportError, asyncio.TimeoutError) as e:
                nome = "PrazoTotal" if isinstance(e, asyncio.TimeoutError) else type(e).__name__
                self._registrar(host, None, t0, inicio, erro=nome)
                raise _Transitorio(nome) from None
            except CorpoGrande:
                self._registrar(host, None, t0, inicio, erro="CorpoGrande")
                raise CorpoGrande(f"{self.fonte}: {host.host} respondeu mais de {self.max_bytes} bytes") from None
        self._registrar(host, resp.status_code, t0, inicio)
        st = resp.status_code
        if st in (401, 403):
            raise ErroAutenticacao(f"{self.fonte}: {host.host} recusou a credencial (HTTP {st})")
        if st in STATUS_RETENTAVEIS:
            seg = interpretar_retry_after(resp.headers.get("Retry-After"), self._relogio())
            if seg:
                host.bloqueado_ate = max(host.bloqueado_ate, self._relogio() + seg)
            raise _Transitorio(f"HTTP {st}")
        if st >= 400:
            raise ErroFonte(f"{self.fonte}: {host.host} respondeu HTTP {st}")
        return resp

    async def _baixar(self, host: _Host, metodo: str, url: str, kw: dict[str, Any]) -> httpx.Response:
        """Requisição em streaming: aborta ao passar de `max_bytes` (não carrega o corpo todo na memória)."""
        req = host.cliente.build_request(metodo, url, **kw)
        resp = await host.cliente.send(req, stream=True)
        try:
            declarado = resp.headers.get("Content-Length", "")
            if declarado.isdigit() and int(declarado) > self.max_bytes:
                raise CorpoGrande()
            partes: list[bytes] = []
            total = 0
            async for pedaco in resp.aiter_bytes():
                total += len(pedaco)
                if total > self.max_bytes:
                    raise CorpoGrande()
                partes.append(pedaco)
        finally:
            await resp.aclose()
        cab = [(k, v) for k, v in resp.headers.multi_items()
               if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
        return httpx.Response(resp.status_code, headers=cab, content=b"".join(partes), request=req)

    def _registrar(self, host: _Host, status: int | None, t0: float, inicio: float, erro: str | None = None) -> None:
        # Só host, status e duração: sem URL/query (pode ter token) e sem cabeçalhos.
        log.info(
            "http_requisicao",
            fonte=self.fonte,
            host=host.host,
            status=status,
            duracao_ms=round((time.perf_counter() - t0) * 1000, 1),
            instante=inicio,
            erro=erro,
        )
