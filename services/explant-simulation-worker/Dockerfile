# syntax=docker/dockerfile:1
# Contexto de build: raiz do repositório (docker-compose.yml). Stages: base, teste, runtime (padrão do compose).
# Python 3.11 como a Lambda: numpy==1.23.5 não tem wheel para 3.12. O explant-shared declara >=3.12
# mas não usa nada do 3.12; por isso `--ignore-requires-python` (decisão registrada na change add-async-simulation-saga, 1.1).
# `--only-binary=:all:`: sem isso o pip recua até um pandas antigo sem wheel e tenta compilar (sem g++ na slim).
FROM python:3.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY services/explant-shared /srv/explant-shared
COPY services/explant-simulation-worker/requirements.txt /tmp/requirements.txt
WORKDIR /app

# Testes: EXPLANT_BUILD_TARGET=teste docker compose run --rm --build --no-deps explant-simulation-worker pytest
FROM base AS teste
RUN pip install --only-binary=:all: --ignore-requires-python -e "/srv/explant-shared[teste]" -r /tmp/requirements.txt
COPY services/explant-simulation-worker/ /app/
COPY proj-lambda/regions.json /app/explant_simulation/regions.json
WORKDIR /app
CMD ["pytest"]

FROM base AS runtime
RUN pip install --only-binary=:all: --ignore-requires-python /srv/explant-shared -r /tmp/requirements.txt
COPY services/explant-simulation-worker/ /app/
COPY proj-lambda/regions.json /app/explant_simulation/regions.json
RUN useradd --system --no-create-home explant
USER explant
CMD ["python", "-m", "explant_simulation.main"]
