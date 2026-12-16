"""Busca por proximidade sem PostGIS: caixa delimitadora (usa o índice btree em lat, lon) + haversine.

Uso (SQLAlchemy `text()` ou psycopg com parâmetros nomeados):

    sql = f"SELECT *, {DISTANCIA_KM_SQL} AS distancia_km FROM leitura.estacao e
            WHERE {CAIXA_SQL} AND {DISTANCIA_KM_SQL} <= :raio_km ORDER BY distancia_km LIMIT :limit"
    params = {**parametros_proximidade(lat, lon, raio_km), "limit": 10}

A coluna alvo é `e.lat`/`e.lon`; para outro alias use `caixa_sql("x")` e `distancia_km_sql("x")`.
"""
import math

RAIO_TERRA_KM = 6371.0088
KM_POR_GRAU_LAT = 111.195


def caixa_sql(alias: str = "e") -> str:
    """Pré-filtro por caixa; parâmetros :lat_min, :lat_max, :lon_min, :lon_max."""
    return (f"({alias}.lat BETWEEN :lat_min AND :lat_max "
            f"AND {alias}.lon BETWEEN :lon_min AND :lon_max)")


def distancia_km_sql(alias: str = "e") -> str:
    """Haversine em km; parâmetros :lat e :lon (ponto de referência)."""
    return (f"(2 * {RAIO_TERRA_KM} * asin(sqrt(least(1.0, "
            f"power(sin(radians({alias}.lat - :lat) / 2), 2) + "
            f"cos(radians(:lat)) * cos(radians({alias}.lat)) * "
            f"power(sin(radians({alias}.lon - :lon) / 2), 2)))))")


CAIXA_SQL = caixa_sql()
DISTANCIA_KM_SQL = distancia_km_sql()


def caixa(lat: float, lon: float, raio_km: float) -> dict[str, float]:
    """Limites da caixa que contém o círculo de raio_km (sem tratar antimeridiano)."""
    dlat = raio_km / KM_POR_GRAU_LAT
    cos_lat = max(math.cos(math.radians(lat)), 1e-6)
    dlon = min(raio_km / (KM_POR_GRAU_LAT * cos_lat), 180.0)
    return {"lat_min": lat - dlat, "lat_max": lat + dlat,
            "lon_min": lon - dlon, "lon_max": lon + dlon}


def parametros_proximidade(lat: float, lon: float, raio_km: float) -> dict[str, float]:
    """Todos os parâmetros nomeados que os fragmentos esperam (+ :raio_km)."""
    return {"lat": lat, "lon": lon, "raio_km": raio_km, **caixa(lat, lon, raio_km)}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Mesma fórmula do SQL, em Python (testes e conferência)."""
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1))
         * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * RAIO_TERRA_KM * math.asin(math.sqrt(min(1.0, a)))
