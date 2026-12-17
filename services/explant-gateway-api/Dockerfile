# syntax=docker/dockerfile:1
# Contexto de build: raiz do repositório (docker-compose.yml). Stages: base, teste, runtime (padrão do compose).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY services/explant-shared /srv/explant-shared
WORKDIR /app

# Testes: EXPLANT_BUILD_TARGET=teste docker compose run --rm --build --no-deps explant-gateway-api pytest
FROM base AS teste
RUN pip install -e "/srv/explant-shared[teste]" fastapi uvicorn
COPY services/explant-gateway-api/ /app/
COPY proj-lambda/regions.json /app/regions.json
CMD ["pytest"]

FROM base AS runtime
RUN pip install /srv/explant-shared fastapi uvicorn
COPY services/explant-gateway-api/ /app/
COPY proj-lambda/regions.json /app/regions.json
RUN useradd --system --no-create-home explant
USER explant
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
