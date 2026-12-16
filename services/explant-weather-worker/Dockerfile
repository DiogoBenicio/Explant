# syntax=docker/dockerfile:1
# Contexto de build: raiz do repositório (docker-compose.yml). Stages: base, teste, runtime (padrão do compose).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY services/explant-shared /srv/explant-shared
COPY services/explant-weather-worker/requirements.txt /tmp/requirements.txt
WORKDIR /app

# Testes: EXPLANT_BUILD_TARGET=teste docker compose run --rm --build --no-deps explant-weather-worker pytest
FROM base AS teste
RUN pip install -e "/srv/explant-shared[teste]" -r /tmp/requirements.txt respx==0.23.1
COPY services/explant-weather-worker/ /app/
WORKDIR /app
CMD ["pytest"]

FROM base AS runtime
RUN pip install /srv/explant-shared -r /tmp/requirements.txt
COPY services/explant-weather-worker/ /app/
RUN useradd --system --no-create-home explant
USER explant
CMD ["python", "-m", "app.main"]
