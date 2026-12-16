"""Execução de uma fonte e agendamento (design D3): estado em `clima.fonte_estado`, linha em
`clima.coleta_execucao`, circuit breaker e saúde na outbox `clima`. Um job APScheduler por fonte.

Fluxo: coletar -> filtrar janela -> `gravar_coleta` (brutas + agregação da hora + upsert, 2.3) ->
estado (+ cursor da fonte) + saúde. Na partida: reaper de execuções presas e trava de 5 min contra crash loop.
Falha consecutiva = execução que termina em erro depois das retentativas do cliente HTTP (D2).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import text

from app.fontes.base import Contexto, ErroAutenticacao, ErroFonte, Janela
from app.http import ClienteHttp
from app.normalizacao import filtrar_janela
from app.persistencia import EXCHANGE, gravar_coleta
from app.registro import RESERVA_GRAVACAO_S, ConfigFonte
from app.saude import TIPO_SAUDE, envelope_saude
from explant_shared.comum import motivo_falha
from explant_shared.contratos import ExecucaoFonte
from explant_shared.outbox import gravar_na_outbox

log = structlog.get_logger("explant.weather.agendador")

CB_LIMITE_PADRAO = 5
CB_PAUSA_MIN_PADRAO = 15
JANELA_HORAS_PADRAO = 6
MISFIRE_S = 60
PARTIDA_MIN_ENTRE_COLETAS = timedelta(minutes=5)  # trava anti crash loop (D3)
ERRO_MAX = 500
CURSOR_MAX_BYTES = 1024 * 1024   # estado da fonte serializado acima disso é erro da execução (P2)


def _inteiro_env(nome: str, padrao: int) -> int:
    return int(os.environ.get(nome) or padrao)


def _positivo(nome: str, valor: int | None, padrao: int) -> int:
    """Parâmetro explícito ou variável de ambiente; 0, negativo ou não numérico falha na partida
    (0 nunca vira o padrão em silêncio)."""
    v = _inteiro_env(nome, padrao) if valor is None else valor
    if v < 1:
        raise ValueError(f"{nome} precisa ser um inteiro >= 1 (recebido {v})")
    return v


@dataclass(frozen=True)
class Estado:
    falhas_consecutivas: int = 0
    pausa_ate: datetime | None = None
    ultimo_sucesso: datetime | None = None


class _ObterExecucao:
    """`ctx.obter` e `ctx.enviar` de uma execução: contam requisições. O GET sem cabeçalho reaproveita a resposta
    da mesma URL (o adaptador chama `estacoes()` e `coletar()` sobre o mesmo snapshot: uma requisição por
    coleta, D7); com cabeçalho nunca usa o cache (token renovado pede resposta nova) e o POST nunca usa (P3)."""

    def __init__(self, cliente: ClienteHttp):
        self._cliente = cliente
        self._cache: dict[str, bytes] = {}
        self.requisicoes = 0

    async def __call__(self, url: str, *, headers: dict[str, str] | None = None) -> bytes:
        if headers:
            self.requisicoes += 1
            return (await self._cliente.get(url, headers=headers)).content
        if url not in self._cache:
            self.requisicoes += 1
            self._cache[url] = (await self._cliente.get(url)).content
        return self._cache[url]

    async def enviar(self, url: str, *, json: Any = None, data: Any = None,
                     headers: dict[str, str] | None = None) -> bytes:
        self.requisicoes += 1
        return (await self._cliente.post(url, json=json, data=data, headers=headers)).content


_NUL_ESCAPADO = re.compile(r"(?<!\\)(?:\\\\)*\\u0000")   # `\u0000` como escape JSON (o jsonb do Postgres o rejeita)


def serializar_cursor(cursor: Any) -> str:
    """JSON do cursor para `clima.fonte_estado.cursor`; `ErroFonte` se não for um objeto, não serializa,
    contém `\\u0000` ou passa de 1 MB. Qualquer exceção da serialização (recursão, surrogate) vira `ErroFonte`."""
    if not isinstance(cursor, dict):
        raise ErroFonte("estado da fonte precisa ser um objeto JSON")
    try:
        texto = json.dumps(cursor, ensure_ascii=False, allow_nan=False)
        tamanho = len(texto.encode())
    except Exception:  # noqa: BLE001 - TypeError, ValueError, RecursionError, UnicodeEncodeError...
        raise ErroFonte("estado da fonte não serializável em JSON") from None
    if _NUL_ESCAPADO.search(texto):
        raise ErroFonte("estado da fonte contém o caractere NUL (\\u0000)")
    if tamanho > CURSOR_MAX_BYTES:
        raise ErroFonte("estado da fonte acima de 1 MB")
    return texto


def _cursor_ou_none(cursor: Any) -> str | None:
    try:
        return serializar_cursor(cursor)
    except ErroFonte:
        return None


def _limpo(texto: str) -> str:
    """Texto seguro para coluna `text` do Postgres: sem NUL e sem surrogate solto."""
    return texto.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def _texto_erro(exc: BaseException) -> str:
    """Mensagem de `ErroFonte` é nossa (host e status, nunca credencial); o resto só tipo e classe."""
    texto = f"{type(exc).__name__}: {exc}" if isinstance(exc, ErroFonte) else motivo_falha(exc)
    return _limpo(texto)[:ERRO_MAX]


class Executor:
    """`gravar` e `agora` são injetáveis (testes). Limites do breaker e janela vêm do ambiente."""

    def __init__(
        self,
        sessionmaker,
        gravar: Callable = gravar_coleta,
        agora: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        cb_limite: int | None = None,
        cb_pausa_min: int | None = None,
        janela_horas: int | None = None,
    ):
        self._sm = sessionmaker
        self._gravar = gravar
        self._agora = agora
        self._cb_limite = _positivo("WEATHER_CB_LIMITE", cb_limite, CB_LIMITE_PADRAO)
        self._cb_pausa = timedelta(minutes=_positivo("WEATHER_CB_PAUSA_MIN", cb_pausa_min, CB_PAUSA_MIN_PADRAO))
        self._janela = timedelta(hours=_positivo("WEATHER_JANELA_HORAS", janela_horas, JANELA_HORAS_PADRAO))

    # ---- estado -------------------------------------------------------------------------------
    @staticmethod
    async def estado_na(sessao, fonte: str) -> Estado:
        linha = (await sessao.execute(
            text("SELECT falhas_consecutivas, pausa_ate, ultimo_sucesso FROM clima.fonte_estado WHERE fonte = :f"),
            {"f": fonte})).first()
        return Estado(*linha) if linha else Estado()

    async def estado(self, fonte: str) -> Estado:
        async with self._sm() as sessao:
            return await self.estado_na(sessao, fonte)

    @staticmethod
    async def _gravar_estado(sessao, fonte: str, agora: datetime, status: str, estado: Estado,
                             cursor: str | None = None) -> None:
        """`cursor` (JSON) None mantém o cursor que já está no banco (`{}` na primeira linha)."""
        await sessao.execute(text(
            "INSERT INTO clima.fonte_estado (fonte, falhas_consecutivas, pausa_ate, ultimo_sucesso, status, atualizado_em, cursor) "
            "VALUES (:f, :n, :p, :u, :s, :a, COALESCE(CAST(CAST(:c AS text) AS jsonb), '{}'::jsonb)) "
            "ON CONFLICT (fonte) DO UPDATE SET "
            "falhas_consecutivas = EXCLUDED.falhas_consecutivas, pausa_ate = EXCLUDED.pausa_ate, "
            "ultimo_sucesso = EXCLUDED.ultimo_sucesso, status = EXCLUDED.status, atualizado_em = EXCLUDED.atualizado_em, "
            "cursor = COALESCE(CAST(CAST(:c AS text) AS jsonb), clima.fonte_estado.cursor)"),
            {"f": fonte, "n": estado.falhas_consecutivas, "p": estado.pausa_ate,
             "u": estado.ultimo_sucesso, "s": status, "a": agora, "c": cursor})

    async def cursor(self, fonte: str) -> dict:
        """Cópia do cursor gravado (`{}` sem linha)."""
        async with self._sm() as sessao:
            bruto = (await sessao.execute(
                text("SELECT cursor::text FROM clima.fonte_estado WHERE fonte = :f"), {"f": fonte})).scalar_one_or_none()
        valor = json.loads(bruto) if bruto else {}
        return valor if isinstance(valor, dict) else {}   # jsonb `null` ou lista: recomeça do zero

    @staticmethod
    async def _publicar_saude(sessao, cfg: ConfigFonte, status: str, estado: Estado,
                              execucao: ExecucaoFonte | None, cid: str | None) -> None:
        env = envelope_saude(cfg.id, cfg.nome, cfg.habilitada, status, estado.ultimo_sucesso, execucao, cid)
        await gravar_na_outbox(sessao, env, EXCHANGE, TIPO_SAUDE, schema="clima")

    # ---- partida ------------------------------------------------------------------------------
    async def _fechar_presas(self, cfg: ConfigFonte) -> int:
        """Reaper: execução `em_andamento` na partida é de um processo que morreu. Fecha como erro e
        conta cada uma no circuit breaker (um crash loop acaba pausando a fonte)."""
        agora = self._agora()
        async with self._sm.begin() as sessao:
            presas = (await sessao.execute(text(
                "UPDATE clima.coleta_execucao SET fim = :fim, status = 'erro', erros = 1, erro = :msg "
                "WHERE fonte = :f AND status = 'em_andamento' RETURNING id"),
                {"fim": agora, "msg": "interrompida: processo encerrado durante a coleta", "f": cfg.id})).all()
            if not presas:
                return 0
            estado = await self.estado_na(sessao, cfg.id)
            falhas = estado.falhas_consecutivas + len(presas)
            pausa = agora + self._cb_pausa if falhas >= self._cb_limite else estado.pausa_ate
            novo = Estado(falhas, pausa, estado.ultimo_sucesso)
            status = "degradada" if pausa and pausa > agora else "falha"
            await self._gravar_estado(sessao, cfg.id, agora, status, novo)
            await self._publicar_saude(sessao, cfg, status, novo, None, None)
        log.warning("execucao_presa_fechada", fonte=cfg.id, execucoes=len(presas), falhas_consecutivas=falhas,
                    pausa_ate=pausa.isoformat() if pausa else None)
        return len(presas)

    async def _coleta_recente(self, fonte: str) -> bool:
        async with self._sm() as sessao:
            ultimo = (await sessao.execute(
                text("SELECT max(inicio) FROM clima.coleta_execucao WHERE fonte = :f"), {"f": fonte})).scalar_one()
        return ultimo is not None and self._agora() - ultimo < PARTIDA_MIN_ENTRE_COLETAS

    async def partida(self, cfg: ConfigFonte) -> str | None:
        """Fecha execuções presas (reaper). Fonte desabilitada ou sem credencial publica a saúde na
        partida, sem nenhuma requisição. Devolve o status publicado (ou None quando a fonte segue
        para o agendamento)."""
        await self._fechar_presas(cfg)
        if cfg.habilitada and not (cfg.requer_credencial and not cfg.credencial_presente):
            return None
        status = "desabilitada" if not cfg.habilitada else "sem_credencial"
        estado = await self.estado(cfg.id)
        async with self._sm.begin() as sessao:
            await self._gravar_estado(sessao, cfg.id, self._agora(), status, estado)
            await self._publicar_saude(sessao, cfg, status, estado, None, None)
        log.info("fonte_nao_agendada", fonte=cfg.id, status=status)
        return status

    # ---- execução -----------------------------------------------------------------------------
    async def executar(self, cfg: ConfigFonte, cliente: ClienteHttp, na_partida: bool = False,
                       memoria: dict | None = None) -> str | None:
        """Uma coleta. Devolve o status de saúde publicado, ou None se a execução foi pulada
        (fonte desabilitada, em pausa do circuit breaker ou, com `na_partida`, última execução
        iniciada há menos de 5 min: evita rajada em crash loop). `memoria` é o dicionário por fonte que o
        `Agendador` mantém enquanto o processo vive (nunca vai ao banco)."""
        if not cfg.habilitada:
            return None
        if na_partida and await self._coleta_recente(cfg.id):
            log.info("coleta_na_partida_adiada", fonte=cfg.id)
            return None
        inicio = self._agora()
        t_loop = asyncio.get_running_loop().time()   # base do prazo (a de `asyncio.timeout_at`)
        janela = timedelta(hours=cfg.janela_horas) if cfg.janela_horas is not None else self._janela
        estado = await self.estado(cfg.id)
        if estado.pausa_ate is not None and estado.pausa_ate > inicio:
            log.info("fonte_em_pausa", fonte=cfg.id, pausa_ate=estado.pausa_ate.isoformat())
            return None
        cid = str(uuid.uuid4())

        if cfg.requer_credencial and not cfg.credencial_presente:
            async with self._sm.begin() as sessao:
                await self._gravar_estado(sessao, cfg.id, inicio, "sem_credencial", estado)
                await self._publicar_saude(sessao, cfg, "sem_credencial", estado, None, cid)
            log.warning("sem_credencial", fonte=cfg.id)
            return "sem_credencial"

        cursor = await self.cursor(cfg.id)   # antes de abrir a execução: falha aqui não deixa linha presa
        async with self._sm.begin() as sessao:
            exec_id = (await sessao.execute(
                text("INSERT INTO clima.coleta_execucao (fonte, inicio, janela_inicio, janela_fim) "
                     "VALUES (:f, :i, :ji, :jf) RETURNING id"),
                {"f": cfg.id, "i": inicio, "ji": inicio - janela, "jf": inicio})).scalar_one()

        obter = _ObterExecucao(cliente)
        prazo = None if cfg.orcamento_s is None else t_loop + cfg.orcamento_s - RESERVA_GRAVACAO_S
        ctx = Contexto(obter=obter, enviar=obter.enviar, cursor=cursor, fonte=cfg.id,
                       memoria={} if memoria is None else memoria, prazo=prazo)
        gravadas, erro = 0, None
        cursor_json: str | None = None      # a gravar no fim; None = manter o anterior
        fase = "coleta"
        try:
            fonte = cfg.construir(ctx)
            estacoes = await fonte.estacoes()
            leituras = await fonte.coletar(Janela(inicio - janela, inicio))
            cursor_json = serializar_cursor(ctx.cursor)   # estado grande demais falha antes de gravar
            leituras, descartadas = filtrar_janela(leituras, inicio, janela)
            if descartadas:
                log.warning("leituras_fora_da_janela", fonte=cfg.id, descartadas=descartadas, mantidas=len(leituras))
            fase = "gravacao"
            resultado = await self._gravar(self._sm, cfg.id, estacoes, leituras, inicio, correlation_id=cid)
            gravadas = resultado.gravadas
        except Exception as exc:  # noqa: BLE001 - toda falha vira execução com erro (D3)
            erro = exc
            # erro na coleta guarda o avanço feito até ali; erro ao gravar desfaz as leituras, então o cursor volta
            cursor_json = None if fase == "gravacao" else _cursor_ou_none(ctx.cursor)

        fim = self._agora()
        for tentativa in (1, 2):
            degradada = erro is None and bool(ctx.degradado)
            if erro is None:
                novo = Estado(0, None, fim)
                status_exec, status = "ok", "degradada" if degradada else "ok"
            else:
                falhas = estado.falhas_consecutivas + 1
                pausa = fim + self._cb_pausa if falhas >= self._cb_limite else None
                novo = Estado(falhas, pausa, estado.ultimo_sucesso)
                status_exec, status = "erro", "degradada" if pausa else "falha"
                if tentativa == 1:
                    self._logar_falha(cfg, erro, falhas, pausa)
            execucao = ExecucaoFonte(inicio=inicio, fim=fim, requisicoes=obter.requisicoes,
                                     gravadas=gravadas, erros=0 if erro is None else 1)
            msg = _texto_erro(erro) if erro is not None else _limpo(ctx.degradado)[:ERRO_MAX] if degradada else None
            try:
                async with self._sm.begin() as sessao:
                    await sessao.execute(
                        text("UPDATE clima.coleta_execucao SET fim = :fim, status = :st, requisicoes = :rq, "
                             "gravadas = :gr, erros = :er, erro = :msg WHERE id = :id"),
                        {"fim": fim, "st": status_exec, "rq": execucao.requisicoes, "gr": gravadas,
                         "er": execucao.erros, "id": exec_id, "msg": msg})
                    await self._gravar_estado(sessao, cfg.id, fim, status, novo, cursor_json)
                    await self._publicar_saude(sessao, cfg, status, novo, execucao, cid)
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - a execução não pode ficar `em_andamento`
                log.error("estado_nao_gravado", fonte=cfg.id, tentativa=tentativa, erro=motivo_falha(exc))
                if tentativa == 2:
                    raise   # o reaper fecha a execução na próxima partida
                # nova tentativa como execução com erro e sem o cursor (mantém o anterior)
                if erro is None:
                    erro = ErroFonte("falha ao gravar o estado da execução")
                    self._logar_falha(cfg, erro, estado.falhas_consecutivas + 1, None)
                cursor_json = None
        if erro is None:
            campos = dict(fonte=cfg.id, requisicoes=execucao.requisicoes, gravadas=gravadas,
                          duracao_s=round((fim - inicio).total_seconds(), 2), correlation_id=cid)
            if degradada:
                log.warning("coleta_degradada", motivo=ctx.degradado[:ERRO_MAX], **campos)
            else:
                log.info("coleta_ok", **campos)
        return status

    @staticmethod
    def _logar_falha(cfg: ConfigFonte, erro: Exception, falhas: int, pausa: datetime | None) -> None:
        campos = dict(fonte=cfg.id, erro=_texto_erro(erro), falhas_consecutivas=falhas,
                      pausa_ate=pausa.isoformat() if pausa else None)
        if isinstance(erro, ErroAutenticacao):
            log.error("falha_autenticacao", **campos)   # a mensagem nunca traz a credencial
        else:
            log.warning("coleta_falhou", **campos)


class Agendador:
    """APScheduler AsyncIO: um job por fonte habilitada e utilizável, `max_instances=1`, `coalesce=True`."""

    def __init__(self, executor: Executor, configs: list[ConfigFonte],
                 cliente_fabrica: Callable[[ConfigFonte], ClienteHttp] = lambda c: ClienteHttp(c.id, c.rate_por_s, max_bytes=c.max_bytes)):
        self._executor = executor
        self._configs = configs
        self._fabrica = cliente_fabrica
        self._clientes: dict[str, ClienteHttp] = {}
        self._memorias: dict[str, dict] = {}  # memória por fonte (token temporário): vive só no processo
        self._na_partida: set[str] = set()   # fontes cuja próxima execução é a da partida (trava de 5 min)
        self._sched = AsyncIOScheduler(timezone=timezone.utc)

    def _utilizavel(self, cfg: ConfigFonte) -> bool:
        return cfg.habilitada and not (cfg.requer_credencial and not cfg.credencial_presente)

    async def _rodar(self, cfg: ConfigFonte) -> None:
        try:
            na_partida = cfg.id in self._na_partida
            self._na_partida.discard(cfg.id)
            await self._executor.executar(cfg, self._clientes[cfg.id], na_partida=na_partida,
                                          memoria=self._memorias.setdefault(cfg.id, {}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - o job nunca derruba o agendador
            log.error("execucao_falhou", fonte=cfg.id, erro=motivo_falha(exc))

    def iniciar(self, executar_na_partida: bool = True) -> None:
        """Roda dentro do loop. A primeira execução é imediata (a pausa persistida do breaker ainda vale)."""
        for cfg in self._configs:
            if not self._utilizavel(cfg):
                continue
            self._clientes[cfg.id] = self._fabrica(cfg)
            extra = {"next_run_time": datetime.now(timezone.utc)} if executar_na_partida else {}  # None pausaria o job
            if executar_na_partida:
                self._na_partida.add(cfg.id)
            self._sched.add_job(
                self._rodar, CronTrigger.from_crontab(cfg.cron, timezone=timezone.utc), args=[cfg], id=cfg.id,
                max_instances=1, coalesce=True, misfire_grace_time=MISFIRE_S, **extra)
            log.info("fonte_agendada", fonte=cfg.id, cron=cfg.cron, rate_por_s=cfg.rate_por_s)
        self._sched.start()

    async def parar(self) -> None:
        if self._sched.running:
            self._sched.shutdown(wait=False)
        for cliente in self._clientes.values():
            await cliente.fechar()
        self._clientes.clear()
