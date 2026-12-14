#!/bin/sh
# Cria schemas e papéis do explant-database (D7). Roda só com volume vazio.
# Senhas vêm do ambiente; nunca são impressas (psql -q, sem set -x).
set -eu

for v in GATEWAY PROJECTOR CLIMATE SIMULATION; do
  eval "val=\${EXPLANT_DB_${v}_PASSWORD:-}"
  [ -n "$val" ] || { echo "EXPLANT_DB_${v}_PASSWORD não definida" >&2; exit 1; }
done

# Senhas passam como variáveis do psql (-v) e entram via :'var' (literal escapado).
psql -q -v ON_ERROR_STOP=1 \
  -v pw_gateway="$EXPLANT_DB_GATEWAY_PASSWORD" \
  -v pw_projector="$EXPLANT_DB_PROJECTOR_PASSWORD" \
  -v pw_climate="$EXPLANT_DB_CLIMATE_PASSWORD" \
  -v pw_simulation="$EXPLANT_DB_SIMULATION_PASSWORD" \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
-- Papéis (um por serviço), sem privilégios extras.
CREATE ROLE explant_gateway    LOGIN PASSWORD :'pw_gateway'    NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE explant_projector  LOGIN PASSWORD :'pw_projector'  NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE explant_climate    LOGIN PASSWORD :'pw_climate'    NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE explant_simulation LOGIN PASSWORD :'pw_simulation' NOSUPERUSER NOCREATEDB NOCREATEROLE;

-- Ninguém cria objetos em public.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- Dono do schema = papel que escreve.
CREATE SCHEMA gateway   AUTHORIZATION explant_gateway;
CREATE SCHEMA leitura   AUTHORIZATION explant_projector;
CREATE SCHEMA projector AUTHORIZATION explant_projector;
CREATE SCHEMA climate   AUTHORIZATION explant_climate;
CREATE SCHEMA simulacao AUTHORIZATION explant_simulation;

-- Leitores do schema leitura.
GRANT USAGE ON SCHEMA leitura TO explant_gateway, explant_climate;
ALTER DEFAULT PRIVILEGES FOR ROLE explant_projector IN SCHEMA leitura
  GRANT SELECT ON TABLES TO explant_gateway, explant_climate;

-- search_path de cada papel: o próprio schema (gateway lê leitura qualificado).
ALTER ROLE explant_gateway    SET search_path = gateway;
ALTER ROLE explant_projector  SET search_path = projector, leitura;
ALTER ROLE explant_climate    SET search_path = climate;
ALTER ROLE explant_simulation SET search_path = simulacao;
SQL
