"""Pool de processos do modelo (design D3): CPU-bound fora do loop; pool quebrado é recriado."""
from __future__ import annotations

import asyncio
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Callable

import structlog

from .execucao import executar_modelo

log = structlog.get_logger("explant.piscina")


class Piscina:
    def __init__(self, processos: int, funcao: Callable = executar_modelo, contexto: str = "spawn") -> None:
        self.processos = processos
        self._funcao = funcao
        self._contexto = multiprocessing.get_context(contexto)
        self._pool: ProcessPoolExecutor | None = None

    def _obter(self) -> ProcessPoolExecutor:
        if self._pool is None:
            self._pool = ProcessPoolExecutor(max_workers=self.processos, mp_context=self._contexto)
        return self._pool

    async def executar(self, parametros: dict, dias: list[dict]) -> dict:
        pool = self._obter()
        try:
            return await asyncio.get_running_loop().run_in_executor(pool, self._funcao, parametros, dias)
        except BrokenProcessPool:
            if self._pool is pool:  # várias chamadas veem a mesma quebra: recria uma vez
                self._pool = None
                pool.shutdown(wait=False, cancel_futures=True)
                log.error("pool_quebrado_recriado")
            raise

    def encerrar(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None
