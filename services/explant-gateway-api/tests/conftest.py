import os

import pytest

PG_GATEWAY = os.environ.get("TESTE_PG_GATEWAY_DSN", "postgresql+asyncpg://explant_gateway:gw@pg:5432/explant")
PG_PROJECTOR = os.environ.get("TESTE_PG_PROJECTOR_DSN", "postgresql+asyncpg://explant_projector:pj@pg:5432/explant")
AMQP = os.environ.get("TESTE_AMQP_URL", "amqp://guest:guest@rabbit:5672/")
