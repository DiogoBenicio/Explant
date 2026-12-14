# syntax=docker/dockerfile:1
# Contexto de build: raiz do repositório (docker-compose.yml). Stages: base, teste, runtime (padrão do compose).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY services/explant-shared /srv/explant-shared
WORKDIR /app

# Testes: EXPLANT_BUILD_TARGET=teste docker compose run --rm --build --no-deps explant-projector-worker pytest
FROM base AS teste
RUN pip install -e "/srv/explant-shared[teste]"
COPY services/explant-projector-worker/ /app/
WORKDIR /app
CMD ["pytest"]

FROM base AS runtime
RUN pip install /srv/explant-shared
COPY services/explant-projector-worker/ /app/
RUN useradd --system --no-create-home explant
USER explant
CMD ["python", "-m", "app.main"]
