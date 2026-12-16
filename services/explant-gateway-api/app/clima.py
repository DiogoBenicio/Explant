"""Rotas de consulta de clima (spec weather-query): leem a projeção `leitura`, somente leitura.

Validação dentro da rota (design D5): um modelo pydantic por rota, chamado explicitamente; o primeiro
erro vira `_erro(400, <mensagem>)`. O 404 também usa `_erro`, nunca `HTTPException` (o handler dele
troca a mensagem por "Rota não encontrada").
"""
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import structlog
from fastapi import FastAPI, Request
from pydantic import BaseModel, ValidationError, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from explant_shared.geo import CAIXA_SQL, DISTANCIA_KM_SQL, parametros_proximidade

from . import config

log = structlog.get_logger()

LIMITE_ESTACOES = 500
LIMITE_PROXIMAS = 50
RAIO_MAXIMO_KM = 200.0
RAIO_PADRAO_KM = 30.0
MAX_LATEST = 500
INTERVALO_MAXIMO = timedelta(days=31)
TAMANHO_MAXIMO_TEXTO = 64
OFFSET_MAXIMO = 10_000_000
_INTEIRO = re.compile(r"[+-]?[0-9]+")  # só dígitos ASCII (sem underscore nem dígitos Unicode)

VARIAVEIS = (
    "chuva_mm", "temperatura_c", "umidade_pct", "pressao_hpa", "vento_ms",
    "vento_dir_graus", "radiacao_mj_m2", "nivel_cm", "vazao_m3s",
)
_COLUNAS_OBS = ", ".join(f"o.{c}" for c in (*VARIAVEIS, "qualidade", "completa"))
_ULTIMA_HORA = (
    "LEFT JOIN LATERAL (SELECT o.hora_utc FROM leitura.observacao_horaria o "
    "WHERE o.fonte = {a}.fonte AND o.codigo = {a}.codigo ORDER BY o.hora_utc DESC LIMIT 1) u ON true"
)


class ConsultaIndisponivel(Exception):
    """A consulta estourou o `statement_timeout` (design D8)."""


# --- validação ---------------------------------------------------------------------------------

def _texto(v: Any, nome: str, obrigatorio: bool = False) -> str | None:
    if v is None:
        if obrigatorio:
            raise ValueError(f"{nome} é obrigatório")
        return None
    v = str(v).strip()
    if not v:
        raise ValueError(f"{nome} não pode ser vazio")
    if not v.isprintable():  # NUL e outros caracteres de controle
        raise ValueError(f"{nome} contém caracteres inválidos")
    if len(v) > TAMANHO_MAXIMO_TEXTO:
        raise ValueError(f"{nome} deve ter até {TAMANHO_MAXIMO_TEXTO} caracteres")
    return v


def _inteiro(v: Any, nome: str, minimo: int, maximo: int | None, padrao: int) -> int:
    if v is None:
        return padrao
    s = str(v).strip()
    if not _INTEIRO.fullmatch(s):
        raise ValueError(f"{nome} deve ser um número inteiro")
    try:
        n = int(s)
    except ValueError:  # mais dígitos que o limite de conversão do Python
        raise ValueError(f"{nome} deve ser um número inteiro") from None
    if n < minimo or (maximo is not None and n > maximo):
        if maximo is None:
            raise ValueError(f"{nome} deve ser maior ou igual a {minimo}")
        raise ValueError(f"{nome} deve estar entre {minimo} e {maximo}")
    return n


def _decimal(v: Any, nome: str, minimo: float, maximo: float, obrigatorio: bool = False) -> float | None:
    if v is None:
        if obrigatorio:
            raise ValueError(f"{nome} é obrigatório")
        return None
    try:
        n = float(str(v).strip())
    except ValueError:
        raise ValueError(f"{nome} deve ser um número") from None
    if not (minimo <= n <= maximo):  # também rejeita nan e inf
        raise ValueError(f"{nome} deve estar entre {minimo:g} e {maximo:g}")
    return n


def _raio(v: Any) -> float:
    if v is None:
        return RAIO_PADRAO_KM
    try:
        n = float(str(v).strip())
    except ValueError:
        raise ValueError("raio_km deve ser um número") from None
    if not (0 < n <= RAIO_MAXIMO_KM):
        raise ValueError(f"raio_km deve ser maior que 0 e até {RAIO_MAXIMO_KM:g}")
    return n


def _instante(v: Any, nome: str) -> datetime:
    if v is None:
        raise ValueError(f"{nome} é obrigatório")
    s = str(v).strip()
    if "T" in s and " " in s:  # "+" sem codificar na query vira espaço
        s = s.replace(" ", "+")
    try:
        d = datetime.fromisoformat(s)
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    except (ValueError, OverflowError):  # OverflowError: o fuso empurra o instante para fora do ano 1..9999
        raise ValueError(f"{nome} deve ser um instante ISO-8601 em UTC") from None


class _Base(BaseModel):
    model_config = {"validate_default": True}


class ConsultaFontes(_Base):
    pass


class ConsultaEstacoes(_Base):
    fonte: str | None = None
    uf: str | None = None
    limit: int = 100
    offset: int = 0

    @field_validator("fonte", mode="before")
    @classmethod
    def _fonte(cls, v):
        return _texto(v, "fonte")

    @field_validator("uf", mode="before")
    @classmethod
    def _uf(cls, v):
        v = _texto(v, "uf")
        return v.upper() if v else v

    @field_validator("limit", mode="before")
    @classmethod
    def _limit(cls, v):
        return _inteiro(v, "limit", 1, LIMITE_ESTACOES, 100)

    @field_validator("offset", mode="before")
    @classmethod
    def _offset(cls, v):
        return _inteiro(v, "offset", 0, OFFSET_MAXIMO, 0)


class ConsultaProximas(_Base):
    lat: float | None = None
    lon: float | None = None
    raio_km: float = RAIO_PADRAO_KM
    limit: int = 10

    @field_validator("lat", mode="before")
    @classmethod
    def _lat(cls, v):
        return _decimal(v, "lat", -90, 90, obrigatorio=True)

    @field_validator("lon", mode="before")
    @classmethod
    def _lon(cls, v):
        return _decimal(v, "lon", -180, 180, obrigatorio=True)

    @field_validator("raio_km", mode="before")
    @classmethod
    def _raio_km(cls, v):
        return _raio(v)

    @field_validator("limit", mode="before")
    @classmethod
    def _limit(cls, v):
        return _inteiro(v, "limit", 1, LIMITE_PROXIMAS, 10)


class ConsultaSerie(_Base):
    fonte: str | None = None
    estacao: str | None = None
    inicio: datetime | None = None
    fim: datetime | None = None

    @field_validator("fonte", mode="before")
    @classmethod
    def _fonte(cls, v):
        return _texto(v, "fonte", obrigatorio=True)

    @field_validator("estacao", mode="before")
    @classmethod
    def _estacao(cls, v):
        return _texto(v, "estacao", obrigatorio=True)

    @field_validator("inicio", mode="before")
    @classmethod
    def _inicio(cls, v):
        return _instante(v, "inicio")

    @field_validator("fim", mode="before")
    @classmethod
    def _fim(cls, v):
        return _instante(v, "fim")

    @model_validator(mode="after")
    def _intervalo(self):
        if self.fim <= self.inicio:
            raise ValueError("fim deve ser posterior a inicio")
        if self.fim - self.inicio > INTERVALO_MAXIMO:
            raise ValueError("Intervalo máximo de 31 dias")
        return self


class ConsultaUltimas(_Base):
    fonte: str | None = None
    uf: str | None = None
    lat: float | None = None
    lon: float | None = None
    raio_km: float | None = None

    @field_validator("fonte", mode="before")
    @classmethod
    def _fonte(cls, v):
        return _texto(v, "fonte")

    @field_validator("uf", mode="before")
    @classmethod
    def _uf(cls, v):
        v = _texto(v, "uf")
        return v.upper() if v else v

    @field_validator("lat", mode="before")
    @classmethod
    def _lat(cls, v):
        return _decimal(v, "lat", -90, 90)

    @field_validator("lon", mode="before")
    @classmethod
    def _lon(cls, v):
        return _decimal(v, "lon", -180, 180)

    @field_validator("raio_km", mode="before")
    @classmethod
    def _raio_km(cls, v):
        return None if v is None else _raio(v)

    @model_validator(mode="after")
    def _ponto(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat e lon devem ser informados juntos")
        if self.raio_km is not None and self.lat is None:
            raise ValueError("raio_km exige lat e lon")
        if self.lat is not None and self.raio_km is None:
            self.raio_km = RAIO_PADRAO_KM
        return self


def _validar(modelo: type[BaseModel], bruto: dict[str, Any]) -> tuple[BaseModel | None, str | None]:
    """Devolve (consulta, None) ou (None, primeira mensagem de erro)."""
    try:
        return modelo.model_validate({k: v for k, v in bruto.items() if v is not None}), None
    except ValidationError as exc:
        erro = exc.errors()[0]
        original = (erro.get("ctx") or {}).get("error")
        return None, str(original) if original is not None else "Parâmetro inválido"


# --- saída -------------------------------------------------------------------------------------

def _iso(d: datetime | None) -> str | None:
    return None if d is None else d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _valor(v: Any) -> Any:
    if isinstance(v, datetime):
        return _iso(v)
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _linha(row, **extra) -> dict:
    d = {k: _valor(v) for k, v in row._mapping.items()}
    d.update(extra)
    return d


# --- acesso ao banco ---------------------------------------------------------------------------

def _estourou_tempo(exc: DBAPIError) -> bool:
    orig = exc.orig
    for o in (orig, getattr(orig, "__cause__", None)):
        if o is not None and (getattr(o, "sqlstate", None) == "57014" or getattr(o, "pgcode", None) == "57014"
                              or type(o).__name__ == "QueryCanceledError"):
            return True
    return False


async def _executar(request: Request, consulta: Callable) -> tuple[Any, datetime | None]:
    """Roda `consulta(con)` numa transação com `statement_timeout`; devolve (dados, atualizado_em)."""
    engine = request.app.state.deps.engine
    try:
        async with engine.begin() as con:
            await con.execute(text("SET TRANSACTION READ ONLY"))  # defesa em profundidade; o papel já é só leitura
            await con.execute(text(f"SET LOCAL statement_timeout = '{config.STATEMENT_TIMEOUT}'"))
            dados = await consulta(con)
            atualizado = (await con.execute(text("SELECT max(atualizado_em) FROM leitura.fonte_saude"))).scalar()
    except DBAPIError as exc:
        if _estourou_tempo(exc):
            log.warning("consulta_estourou_tempo", caminho=request.url.path, detalhe=str(exc.orig)[:200])
            raise ConsultaIndisponivel from exc
        raise
    return dados, atualizado


def _where(condicoes: list[str]) -> str:
    return ("WHERE " + " AND ".join(condicoes)) if condicoes else ""


# --- rotas -------------------------------------------------------------------------------------

def registrar(app: FastAPI, erro: Callable) -> None:
    """Registra as rotas e o handler do 503 no app (`erro` é o `_erro` do main)."""

    def cid(request: Request) -> str | None:
        return request.scope.get("state", {}).get("correlation_id")

    @app.exception_handler(ConsultaIndisponivel)
    async def _indisponivel(request: Request, exc: ConsultaIndisponivel):
        return erro(503, "Serviço indisponível", cid(request))

    @app.get("/api/sources")
    async def fontes(request: Request):
        async def consulta(con):
            r = await con.execute(text(
                "SELECT fonte, nome, habilitada, status, ultimo_sucesso FROM leitura.fonte_saude ORDER BY fonte"))
            return r.fetchall()

        rows, atualizado = await _executar(request, consulta)
        itens = []
        for r in rows:
            habilitada = bool(r.habilitada)
            itens.append({
                "id": r.fonte,
                "nome": r.nome,
                "habilitada": habilitada,
                "status": r.status if habilitada else "desabilitada",
                "ultimo_sucesso": _iso(r.ultimo_sucesso) if habilitada else None,
            })
        return {"itens": itens, "atualizado_em": _iso(atualizado)}

    @app.get("/api/stations")
    async def estacoes(request: Request, fonte: str | None = None, uf: str | None = None,
                       limit: str | None = None, offset: str | None = None):
        q, msg = _validar(ConsultaEstacoes, {"fonte": fonte, "uf": uf, "limit": limit, "offset": offset})
        if q is None:
            return erro(400, msg, cid(request))
        condicoes, params = [], {"limit": q.limit, "offset": q.offset}
        if q.fonte:
            condicoes.append("e.fonte = :fonte")
            params["fonte"] = q.fonte
        if q.uf:
            condicoes.append("e.uf = :uf")
            params["uf"] = q.uf
        where = _where(condicoes)

        async def consulta(con):
            filtros = {k: v for k, v in params.items() if k in ("fonte", "uf")}
            total = (await con.execute(text(f"SELECT count(*) FROM leitura.estacao e {where}"), filtros)).scalar()
            r = await con.execute(text(
                "WITH p AS (SELECT e.fonte, e.codigo, e.nome, e.lat, e.lon, e.uf FROM leitura.estacao e "
                f"{where} ORDER BY e.fonte, e.codigo LIMIT :limit OFFSET :offset) "
                f"SELECT p.*, u.hora_utc AS ultima_hora FROM p {_ULTIMA_HORA.format(a='p')} "
                "ORDER BY p.fonte, p.codigo"), params)
            return total, r.fetchall()

        (total, rows), atualizado = await _executar(request, consulta)
        return {"total": total, "itens": [_linha(r) for r in rows], "atualizado_em": _iso(atualizado)}

    @app.get("/api/stations/nearest")
    async def proximas(request: Request, lat: str | None = None, lon: str | None = None,
                       raio_km: str | None = None, limit: str | None = None):
        q, msg = _validar(ConsultaProximas, {"lat": lat, "lon": lon, "raio_km": raio_km, "limit": limit})
        if q is None:
            return erro(400, msg, cid(request))
        params = {**parametros_proximidade(q.lat, q.lon, q.raio_km), "limit": q.limit}

        async def consulta(con):
            r = await con.execute(text(
                "WITH p AS (SELECT e.fonte, e.codigo, e.nome, e.lat, e.lon, e.uf, "
                f"{DISTANCIA_KM_SQL} AS distancia_km FROM leitura.estacao e "
                f"WHERE {CAIXA_SQL} AND {DISTANCIA_KM_SQL} <= :raio_km "
                "ORDER BY distancia_km, e.fonte, e.codigo LIMIT :limit) "
                f"SELECT p.*, u.hora_utc AS ultima_hora FROM p {_ULTIMA_HORA.format(a='p')} "
                "ORDER BY p.distancia_km, p.fonte, p.codigo"), params)
            return r.fetchall()

        rows, atualizado = await _executar(request, consulta)
        itens = [_linha(r, distancia_km=round(r.distancia_km, 3)) for r in rows]
        return {"itens": itens, "atualizado_em": _iso(atualizado)}

    @app.get("/api/observations")
    async def serie(request: Request, fonte: str | None = None, estacao: str | None = None,
                    inicio: str | None = None, fim: str | None = None):
        q, msg = _validar(ConsultaSerie, {"fonte": fonte, "estacao": estacao, "inicio": inicio, "fim": fim})
        if q is None:
            return erro(400, msg, cid(request))
        chave = {"fonte": q.fonte, "codigo": q.estacao}

        async def consulta(con):
            r = await con.execute(text(
                f"SELECT o.hora_utc, {_COLUNAS_OBS} FROM leitura.observacao_horaria o "
                "WHERE o.fonte = :fonte AND o.codigo = :codigo AND o.hora_utc >= :inicio AND o.hora_utc < :fim "
                "ORDER BY o.hora_utc"), {**chave, "inicio": q.inicio, "fim": q.fim})
            rows = r.fetchall()
            if rows:
                return rows
            # série vazia: só é 404 se a chave não existe no catálogo nem tem observação em hora alguma
            existe = (await con.execute(text(
                "SELECT EXISTS (SELECT 1 FROM leitura.estacao WHERE fonte = :fonte AND codigo = :codigo) "
                "OR EXISTS (SELECT 1 FROM leitura.observacao_horaria WHERE fonte = :fonte AND codigo = :codigo)"),
                chave)).scalar()
            return rows if existe else None

        rows, atualizado = await _executar(request, consulta)
        if rows is None:
            return erro(404, "Estação não encontrada", cid(request))
        return {"fonte": q.fonte, "estacao": q.estacao, "itens": [_linha(r) for r in rows],
                "atualizado_em": _iso(atualizado)}

    @app.get("/api/observations/latest")
    async def ultimas(request: Request, fonte: str | None = None, uf: str | None = None,
                      lat: str | None = None, lon: str | None = None, raio_km: str | None = None):
        q, msg = _validar(ConsultaUltimas, {"fonte": fonte, "uf": uf, "lat": lat, "lon": lon, "raio_km": raio_km})
        if q is None:
            return erro(400, msg, cid(request))
        condicoes, params = [], {"limite": MAX_LATEST}
        if q.fonte:
            condicoes.append("e.fonte = :fonte")
            params["fonte"] = q.fonte
        if q.uf:
            condicoes.append("e.uf = :uf")
            params["uf"] = q.uf
        distancia, ordem = "", "e.fonte, e.codigo"
        if q.lat is not None:
            params.update(parametros_proximidade(q.lat, q.lon, q.raio_km))
            condicoes += [CAIXA_SQL, f"{DISTANCIA_KM_SQL} <= :raio_km"]
            distancia = f", {DISTANCIA_KM_SQL} AS distancia_km"
            ordem = "distancia_km, e.fonte, e.codigo"
        saida = ordem.replace("e.", "p.")

        async def consulta(con):
            # o corte em 500 vale para as estações (antes do LATERAL): uma estação sem observação ocupa
            # uma vaga e não aparece (design D6)
            r = await con.execute(text(
                "WITH p AS (SELECT e.fonte, e.codigo, e.nome, e.lat, e.lon, e.uf"
                f"{distancia} FROM leitura.estacao e {_where(condicoes)} ORDER BY {ordem} LIMIT :limite) "
                "SELECT p.fonte, p.codigo, p.nome, p.lat, p.lon, p.uf, o.hora_utc, "
                f"{_COLUNAS_OBS}{', p.distancia_km' if distancia else ''} FROM p "
                "JOIN LATERAL (SELECT * FROM leitura.observacao_horaria o "
                "WHERE o.fonte = p.fonte AND o.codigo = p.codigo ORDER BY o.hora_utc DESC LIMIT 1) o ON true "
                f"ORDER BY {saida}"), params)
            return r.fetchall()

        rows, atualizado = await _executar(request, consulta)
        itens = [_linha(r) if distancia == "" else _linha(r, distancia_km=round(r.distancia_km, 3)) for r in rows]
        return {"itens": itens, "atualizado_em": _iso(atualizado)}
