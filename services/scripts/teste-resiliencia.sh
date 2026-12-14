#!/usr/bin/env bash
# Teste de resiliência do broker (D10): test_broker_fora_30s_sem_perda, orquestrado no host porque o
# container de teste não tem o socket do Docker. Protocolo por arquivos em SINAL_DIR: o teste cria
# `pronto`; o host para o broker por N s, cria `parado`, religa e cria `voltou`. O teste grava na outbox
# durante a janela e confere zero perda. Pré-requisito: `docker compose up -d` (banco e broker saudáveis).
# Usa o papel admin do banco e o usuário do broker do .env (credenciais de teste; nada é impresso).
# Uso: services/scripts/teste-resiliencia.sh [segundos_parado=30]
set -euo pipefail

PARADO="${1:-30}"
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$RAIZ"

set -a; . ./.env; set +a
PG_DSN="postgresql+asyncpg://${EXPLANT_DB_ADMIN_USER:-explant_admin}:${EXPLANT_DB_ADMIN_PASSWORD}@explant-database:5432/${EXPLANT_DB_NAME:-explant}"
AMQP_URL="amqp://${RABBITMQ_USER:-explant}:${RABBITMQ_PASSWORD}@explant-mensageria-broker:5672/"

SINAL_DIR="$(mktemp -d)"
chmod 777 "$SINAL_DIR"
trap 'docker compose start explant-mensageria-broker >/dev/null 2>&1 || true; rm -rf "$SINAL_DIR"' EXIT

export EXPLANT_BUILD_TARGET=teste
echo ">> build da imagem de teste"
docker compose build explant-gateway-api >/dev/null

echo ">> pytest -k broker_fora_30s da biblioteca (broker parado por ${PARADO}s no meio)"
docker compose run --rm --no-deps --user "$(id -u):$(id -g)" \
  -e TESTE_PG_DSN="$PG_DSN" -e TESTE_AMQP_URL="$AMQP_URL" -e SINAL_DIR=/sinal \
  -v "$SINAL_DIR:/sinal" \
  explant-gateway-api pytest -p no:cacheprovider /srv/explant-shared/tests -m integracao -k broker_fora_30s &
PID_TESTE=$!

for _ in $(seq 1 600); do   # espera o teste ficar pronto (até 60 s)
  [ -e "$SINAL_DIR/pronto" ] && break
  kill -0 "$PID_TESTE" 2>/dev/null || break
  sleep 0.1
done
[ -e "$SINAL_DIR/pronto" ] || { echo "teste não sinalizou 'pronto'" >&2; wait "$PID_TESTE"; exit 1; }

echo ">> parando o broker por ${PARADO}s"
docker compose stop explant-mensageria-broker >/dev/null
touch "$SINAL_DIR/parado"
sleep "$PARADO"
echo ">> religando o broker"
docker compose start explant-mensageria-broker >/dev/null
touch "$SINAL_DIR/voltou"

wait "$PID_TESTE"
