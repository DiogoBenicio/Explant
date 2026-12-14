"""Relay da outbox (design D5): LISTEN/NOTIFY + varredura de segurança."""
from __future__ import annotations

import asyncio
from typing import Protocol

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from explant_shared.envelope import Envelope
from explant_shared.logs import contexto_mensagem
from explant_shared.comum import motivo_falha, schema_valido
from explant_shared.outbox import canal_notify
from explant_shared.publicador import MensagemDevolvida

log = structlog.get_logger("explant.relay")


class _Publica(Protocol):
    async def publicar(self, envelope: Envelope, exchange: str, routing_key: str) -> None: ...


class Relay:
    def __init__(
        self,
        engine: AsyncEngine,
        publicador: _Publica,
        schema: str,
        intervalo: float = 1.0,
        lote: int = 100,
    ):
        self._engine = engine
        self._pub = publicador
        self._s = schema_valido(schema)
        self._canal = canal_notify(schema)
        self._intervalo = intervalo
        self._lote = lote
        self._acordar = asyncio.Event()
        self._parar = asyncio.Event()
        self._tarefa: asyncio.Task | None = None

    async def _falhou(self, con, id_: int) -> None:
        await con.execute(
            text(f"UPDATE {self._s}.outbox SET tentativas = tentativas + 1 WHERE id = :i"), {"i": id_}
        )

    async def _enviar(self, con, id_: int, env: str, exchange: str, rk: str) -> int | None:
        """Envia uma linha. 1 = enviada; 0 = falha só desta linha; None = broker indisponível (parar)."""
        try:
            env_obj = Envelope.de_json(env)
        except Exception as exc:  # linha inválida: isolada, conta tentativa, não trava as seguintes
            log.warning("relay_envelope_invalido", outbox_id=id_, erro=motivo_falha(exc))
            await self._falhou(con, id_)
            return 0
        with contexto_mensagem(env_obj):
            try:
                await self._pub.publicar(env_obj, exchange, rk)
            except MensagemDevolvida:  # sem fila ligada: não é enviada; tenta de novo no próximo ciclo
                log.warning("relay_sem_rota", outbox_id=id_, exchange=exchange, routing_key=rk)
                await self._falhou(con, id_)
                return 0
            except Exception as exc:  # broker fora, sem confirmação, etc.
                log.warning("relay_falha_publicar", outbox_id=id_, erro=motivo_falha(exc))
                await self._falhou(con, id_)
                return None
            log.info("publicada", exchange=exchange, routing_key=rk)
        await con.execute(
            text(f"UPDATE {self._s}.outbox SET enviado_em = now() WHERE id = :i"), {"i": id_}
        )
        return 1

    async def processar_lote(self) -> int:
        """Publica pendentes em ordem de id; devolve quantas foram enviadas.

        Falha de broker (fora, sem confirmação): registra a tentativa e para o lote (preserva a ordem).
        Falha da própria linha (envelope inválido ou mensagem devolvida por falta de rota): conta
        a tentativa e segue para as próximas, para uma linha ruim não travar a fila inteira (a ordem
        não é garantida, kb-messaging). A linha continua pendente. Linhas travadas por outro relay são puladas.
        """
        enviadas = 0
        async with self._engine.begin() as con:
            linhas = (
                await con.execute(
                    text(
                        f"SELECT id, envelope::text, exchange, routing_key FROM {self._s}.outbox "
                        "WHERE enviado_em IS NULL ORDER BY id LIMIT :n FOR UPDATE SKIP LOCKED"
                    ),
                    {"n": self._lote},
                )
            ).all()
            for id_, env, exchange, rk in linhas:
                resultado = await self._enviar(con, id_, env, exchange, rk)
                if resultado is None:  # broker fora: para o lote
                    break
                enviadas += resultado
        return enviadas

    async def _escutar(self):
        raw = await self._engine.raw_connection()
        drv = raw.driver_connection
        self._cb = lambda *_: self._acordar.set()
        await drv.add_listener(self._canal, self._cb)
        return raw, drv

    async def _rodar(self) -> None:
        raw = drv = None
        try:
            raw, drv = await self._escutar()
        except Exception as exc:
            log.warning("relay_listen_indisponivel", erro=motivo_falha(exc))
        try:
            while not self._parar.is_set():
                try:
                    while await self.processar_lote() >= 1:
                        pass
                except Exception as exc:
                    log.warning("relay_erro_ciclo", erro=motivo_falha(exc))
                try:
                    await asyncio.wait_for(self._acordar.wait(), self._intervalo)
                except asyncio.TimeoutError:
                    pass
                self._acordar.clear()
        finally:
            if raw is not None:
                try:
                    await drv.remove_listener(self._canal, self._cb)
                finally:
                    raw.close()  # devolve ao pool (síncrono)

    def iniciar(self) -> None:
        self._tarefa = asyncio.create_task(self._rodar())

    async def parar(self) -> None:
        self._parar.set()
        self._acordar.set()
        if self._tarefa:
            await self._tarefa
