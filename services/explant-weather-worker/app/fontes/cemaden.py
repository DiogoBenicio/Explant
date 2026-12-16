"""Fonte CEMADEN (PED, rede 11 = pluviômetros automáticos). Design D1-D6 da change add-weather-source-cemaden.

Token temporário do SGAA (POST) fica em `ctx.memoria` (processo, por fonte, nunca no banco): o adaptador é
reconstruído a cada execução. E-mail, senha e token nunca entram em mensagem de erro nem em log.
Chuva: leituras de 10 min (sensor 10, mm) com fim em `datahora` (UTC); o núcleo soma por hora.
"""
from __future__ import annotations

import asyncio
import json
import math
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any

import structlog

from .base import (Contexto, ContratoQuebrado, Definicao, ErroAutenticacao, ErroFonte, EstacaoBruta, Janela,
                   LeituraBruta, coletar_por_item)

log = structlog.get_logger("explant.weather.cemaden")

URL_TOKEN = "https://sgaa.cemaden.gov.br/SGAA/rest/controle-token/tokens"
URL_DADOS = "https://sws.cemaden.gov.br/PED/rest/pcds/pcds-dados-recentes"
REDE = "11"
MARGEM_TOKEN_S = 120   # token com menos que isso de validade não é guardado nem reutilizado

UFS = ("AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE",
       "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO")

# id_sensor -> variável canônica (a chuva já vem em mm acumulados nos 10 min que terminam em `datahora`)
SENSORES = {10: "chuva_mm", 60: "temperatura_c", 90: "umidade_pct"}

_relogio = time.monotonic   # injetável nos testes


def _numero(v: Any) -> float | None:
    if v is None or isinstance(v, bool) or v == "":
        return None
    if isinstance(v, str) and "_" in v:   # float() aceita "1_000"
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _instante_utc(texto: Any) -> datetime | None:
    """"YYYY-MM-DD HH:MM:SS" (UTC) -> aware; None se inválido ou fora de 2000-2100."""
    if not isinstance(texto, str) or not texto:
        return None
    try:
        d = datetime.fromisoformat(texto[:19].replace(" ", "T")).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return d if 2000 <= d.year <= 2100 else None


def _id_sensor(v: Any) -> int | None:
    """`id_sensor` como int; texto só de dígitos ASCII também vale ("10"). Outro tipo (float, bool, lista) = None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        t = v.strip()
        if t.isascii() and t.isdigit() and len(t) <= 9:
            return int(t)
    return None


def _coordenada_valida(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    return not (abs(lat) < 0.01 and abs(lon) < 0.01)   # (0,0) = "sem posição"


def ufs_configuradas(env: Any) -> list[str]:
    """`CEMADEN_UFS` (vírgulas); vazio = todas. UF desconhecida é erro de configuração."""
    bruto = (env.get("CEMADEN_UFS") or "").strip()
    if not bruto:
        return list(UFS)
    saida: list[str] = []
    for parte in bruto.split(","):
        uf = parte.strip().upper()
        if not uf:
            continue
        if uf not in UFS:
            raise ErroFonte(f"CEMADEN_UFS com UF desconhecida: {uf[:8]!r}")
        if uf not in saida:
            saida.append(uf)
    return saida or list(UFS)


class FonteCemaden:
    id = "cemaden"
    requer_credencial = True

    def __init__(self, ctx: Contexto) -> None:
        if ctx.enviar is None:
            raise ErroFonte("CEMADEN precisa de ctx.enviar (POST)")
        self._ctx = ctx
        self._ufs = ufs_configuradas(ctx.env)
        self._renovou = False   # renovação por 401/403: uma por execução
        self._dados: tuple[list[EstacaoBruta], list[LeituraBruta]] | None = None

    # --- token ---------------------------------------------------------------------------------------

    def _valido(self) -> str | None:
        t = self._ctx.memoria.get("token")
        if t and _relogio() < t["expira"]:
            return t["valor"]
        return None

    async def _token(self, recusado: str | None = None) -> str:
        """Token da memória ou novo. `recusado` = token que a origem rejeitou: só ele é descartado, e se outra
        chamada já renovou, o novo é reaproveitado (um POST por renovação)."""
        mem = self._ctx.memoria
        lock = mem.setdefault("lock", asyncio.Lock())
        async with lock:
            atual = self._valido()
            if atual is not None and atual != recusado:
                return atual
            mem.pop("token", None)
            email = (self._ctx.env.get("CEMADEN_EMAIL") or "").strip()
            senha = self._ctx.env.get("CEMADEN_PASSWORD") or ""
            if not email or not senha:
                raise ErroAutenticacao("cemaden: credenciais ausentes")
            corpo = await self._ctx.enviar(URL_TOKEN, json={"email": email, "password": senha})
            try:
                dados = json.loads(corpo)
            except ValueError:
                raise ContratoQuebrado("cemaden: resposta do SGAA não é JSON") from None
            token = dados.get("token") if isinstance(dados, dict) else None
            restante = _numero(dados.get("timeToExp")) if isinstance(dados, dict) else None
            if not isinstance(token, str) or not token or restante is None or restante <= MARGEM_TOKEN_S:
                raise ErroFonte("cemaden: token recebido inválido ou prestes a vencer")
            mem["token"] = {"valor": token, "expira": _relogio() + restante - MARGEM_TOKEN_S}
            return token

    # --- dados ---------------------------------------------------------------------------------------

    async def _consultar_uf(self, uf: str) -> list:
        url = f"{URL_DADOS}?rede={REDE}&uf={uf}"
        token = await self._token()
        try:
            corpo = await self._ctx.obter(url, headers={"token": token})
        except ErroAutenticacao:
            if self._renovou:
                raise
            self._renovou = True
            token = await self._token(recusado=token)
            corpo = await self._ctx.obter(url, headers={"token": token})
        try:
            dados = json.loads(corpo)
        except ValueError:
            raise ContratoQuebrado("cemaden: resposta da PED não é JSON") from None
        if not isinstance(dados, list):
            raise ContratoQuebrado("cemaden: resposta da PED não é uma lista")
        return dados

    def _ordem(self) -> list[str]:
        """Rodízio: recomeça na UF seguinte à última concluída, para que um ciclo que não cabe no orçamento ainda
        cubra todas as UFs ao longo das execuções."""
        ultima = self._ctx.cursor.get("ultima")
        i = self._ufs.index(ultima) + 1 if ultima in self._ufs else 0
        return self._ufs[i:] + self._ufs[:i]

    @staticmethod
    def _classificar(d: Any, descartes: Counter) -> tuple[bool, tuple | None]:
        """(estrutura válida, registro útil). Estrutura válida = objeto com estação, hora e `id_sensor` legíveis;
        sensor fora de `SENSORES` é válido mas não útil (ignorado); valor ilegível é descartado e contado."""
        if not isinstance(d, dict):
            descartes["registro"] += 1
            return False, None
        sensor = _id_sensor(d.get("id_sensor"))
        fim = _instante_utc(d.get("datahora"))
        codigo = str(d.get("codestacao") or "").strip()
        if sensor is None:
            descartes["id_sensor"] += 1
        if fim is None:
            descartes["datahora"] += 1
        if not codigo:
            descartes["codestacao"] += 1
        if sensor is None or fim is None or not codigo:
            return False, None
        variavel = SENSORES.get(sensor)
        if variavel is None:
            descartes["sensor_ignorado"] += 1
            return True, None
        valor = _numero(d.get("valor"))
        if valor is None:
            descartes["valor"] += 1
            return True, None
        return True, (d, codigo, fim, variavel, valor)

    async def _carregar(self) -> tuple[list[EstacaoBruta], list[LeituraBruta]]:
        """Uma consulta por UF por execução; `estacoes()` e `coletar()` partilham o resultado."""
        if self._dados is None:
            descartes: Counter = Counter()

            async def por_uf(uf: str) -> list[tuple]:
                try:
                    brutos = await self._consultar_uf(uf)
                    validos, uteis = 0, []
                    for d in brutos:
                        ok, registro = self._classificar(d, descartes)
                        validos += ok
                        if registro is not None:
                            uteis.append(registro)
                    if brutos and not validos:
                        raise ContratoQuebrado("cemaden: nenhum registro de uma UF está no formato esperado")
                except (ErroAutenticacao, asyncio.CancelledError):
                    raise
                except ErroFonte:
                    self._ctx.cursor["ultima"] = uf   # tentada: não repete primeiro no próximo ciclo
                    raise
                self._ctx.cursor["ultima"] = uf
                return uteis

            try:
                registros = await coletar_por_item(self._ordem(), por_uf, self._ctx)
            finally:
                if descartes:
                    log.warning("cemaden_registros_descartados", **dict(descartes))
            self._dados = self._transformar(registros)
        return self._dados

    @staticmethod
    def _transformar(registros: list[tuple]) -> tuple[list[EstacaoBruta], list[LeituraBruta]]:
        estacoes: dict[str, EstacaoBruta] = {}
        leituras: dict[tuple[str, datetime, str], LeituraBruta] = {}
        for d, codigo, fim, variavel, valor in registros:
            if codigo not in estacoes:
                lat, lon = _numero(d.get("latitude")), _numero(d.get("longitude"))
                ok = _coordenada_valida(lat, lon)
                estacoes[codigo] = EstacaoBruta(
                    codigo=codigo, nome=str(d.get("nome") or "").strip(),
                    lat=lat if ok else None, lon=lon if ok else None, tipo="pluviometrica",
                    municipio=(str(d["cidade"]).strip() or None) if d.get("cidade") else None,
                    uf=(str(d["uf"]).strip().upper() or None) if d.get("uf") else None)
            # repetição do mesmo sensor no mesmo instante não pode contar duas vezes na soma da hora
            leituras.setdefault((codigo, fim, variavel), LeituraBruta(codigo, fim, {variavel: valor}))
        return list(estacoes.values()), list(leituras.values())

    async def estacoes(self) -> list[EstacaoBruta]:
        return (await self._carregar())[0]

    async def coletar(self, janela: Janela) -> list[LeituraBruta]:
        return (await self._carregar())[1]


DEFINICAO = Definicao(
    id="cemaden",
    nome="CEMADEN",
    prefixo="CEMADEN",
    cron_padrao="*/20 * * * *",
    construir=FonteCemaden,
    credenciais=("CEMADEN_EMAIL", "CEMADEN_PASSWORD"),
)
