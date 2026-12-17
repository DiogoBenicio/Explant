# 🌱 Explant

**Transforming farmers into agents of planetary regeneration through science and technology.**

---

## About

Our planet's resources are limited — and unsustainable agricultural practices threaten global food production.

**Explant presents a sustainable solution.**

Using historical climate data from NASA and the UN's AquaCrop model, the app works as a real crop simulator that teaches, in an interactive and gamified way, how to achieve larger and better harvests while preserving soil and biodiversity.

Validated in numerous studies, the model achieves up to 98% accuracy when calibrated for local conditions.

By combining technology, science, and sustainability, Explant transforms producers into protagonists of planetary regeneration.

---

## Features

- 🌍 **Global Coverage**: Simulate crops in 21 regions across 6 continents
- 📊 **Scientific Accuracy**: Based on FAO's AquaCrop-OS model (up to 98% precision)
- 🛰️ **Real Climate Data**: Powered by NASA POWER API
- 🌾 **Multiple Crops**: Support for Maize, Wheat, Rice, Cotton, Potato, Tomato, and Soybean
- 💧 **Water Efficiency**: Optimize irrigation strategies and water usage
- 📈 **Performance Metrics**: Track biomass, yield, and soil water balance

---

## Technology Stack

- **Backend**: AWS Lambda (Python 3.11)
- **Container**: Docker with ECR deployment
- **Climate Data**: NASA POWER API
- **Crop Model**: AquaCrop-OSPy v3.0.11
- **Infrastructure**: Serverless architecture (AWS Free Tier compatible)

---

## Explant Screens

![Explant Screen 1](pics/img1.png)

![Explant Screen 2](pics/img2.png)

![Explant Screen 3](pics/img3.png)


## API Overview

### Endpoint

```
POST https://wmjhsuoycqmjacablbpjyyzxwq0uohnz.lambda-url.us-east-1.on.aws/
```

### Request

```bash
curl -X POST https://wmjhsuoycqmjacablbpjyyzxwq0uohnz.lambda-url.us-east-1.on.aws/ \
  -H "Content-Type: application/json" \
  -d '{
    "regiao": 60,
    "dt_i": "2024-10-15",
    "dt_f": "2025-03-15",
    "daily": false,
    "agua": "FC",
    "crop": "Maize"
  }'
```

### Parameters

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `regiao` | integer | ✅ Yes | - | Region ID (see available regions below) |
| `dt_i` | string | ✅ Yes | - | Start date (format: `YYYY-MM-DD`) |
| `dt_f` | string | ✅ Yes | - | End date (format: `YYYY-MM-DD`), must be after `dt_i` |
| `daily` | boolean | ❌ No | `true` | Daily data if `true`, weekly if `false`. Must be a JSON boolean (`"false"` as text is rejected) |
| `agua` | string or number | ❌ No | `"FC"` | Initial soil water content: `"FC"`, `"WP"`, `"SAT"`, or a percentage from 0 to 100 (number or numeric text) of the soil's available water |
| `crop` | string | ❌ No | `"Maize"` | Crop type, one of the supported crops below |

### Response

```json
{
  "crescimento": [
    {
      "alt_cm": 10.5,
      "bio_ton": 0.15
    },
    {
      "alt_cm": 25.3,
      "bio_ton": 0.42
    }
  ],
  "solo": {
    "regiao": "Darling Downs-Queensland",
    "infilt": 450.2,
    "escoa": 23.1,
    "percol": 125.4,
    "stress": 15.8,
    "efic": 2.45,
    "prod": 8.75
  }
}
```

### Errors

All errors return a JSON body with an `error` message. Input is validated before any climate data is fetched.

| Status | When | Extra fields |
|--------|------|--------------|
| `400` | Missing `regiao` | `regioes_validas` |
| `400` | Unknown region | valid ids listed in `error` |
| `400` | Missing or non-text `dt_i`/`dt_f` | `formato` |
| `400` | Date not in `YYYY-MM-DD` format, or `dt_f` not after `dt_i` | - |
| `400` | `daily` is not a JSON boolean | - |
| `400` | `crop` is not one of the supported crops | `culturas_validas` |
| `400` | `agua` is not `"FC"`, `"WP"`, `"SAT"` or a percentage from 0 to 100 | `formato` |
| `502` | NASA POWER request failed | `details` |
| `502` | NASA POWER returned missing values (`-999`) for some days | `error: "Dados climáticos incompletos"`, `details` with the affected dates |
| `500` | Unexpected internal error | `details` |

A season in which the crop never accumulates biomass returns `200` with `crescimento: []`; when the model records no final harvest statistics, `prod` and `efic` are `0`.

### Available Regions

The catalog has 21 regions. Names are the ones returned by the API in `solo.regiao`.

#### South America (Brazil)
- `1` - Uberlândia-MG (SandyLoam)
- `10` - Santarém-PA (ClayLoam)
- `11` - Ji-Paraná-RO (Clay)
- `12` - Sinop-MT (Transição) (SandyClayLoam)

#### Africa (Sahel)
- `20` - Kano-Nigéria (SandyLoam)
- `21` - Zinder-Níger (Sand)
- `22` - Ouagadougou-Burkina Faso (SandyLoam)

#### Asia
- `30` - Punjab-Índia (SiltLoam)
- `31` - Uttar Pradesh-Índia (ClayLoam)
- `32` - Central Luzon-Filipinas (Clay)
- `33` - Delta do Mekong-Vietnã (Clay)

#### Europe
- `40` - Flevopolder-Holanda (ClayLoam)
- `41` - Beauce-França (SiltLoam)
- `42` - Champagne-França (SiltClayLoam)

#### North America
- `50` - Iowa-EUA (Corn Belt) (SiltLoam)
- `51` - Illinois-EUA (SiltLoam)
- `52` - Nebraska-EUA (SiltClayLoam)
- `53` - Kansas-EUA (SiltLoam)

#### Oceania
- `60` - Darling Downs-Queensland (Clay)
- `61` - Riverina-NSW (ClayLoam)
- `62` - Esperance-Western Australia (SandyLoam)

#### Adding a region

The single source of truth is `proj-lambda/regions.json` (`id`, `nome`, `lat`, `lon`, `solo`, `continente`). To add or change a region:

1. Edit `proj-lambda/regions.json`.
2. Regenerate the frontend copy: `python3 scripts/sync_regions.py` (writes `explant-web/regions.js`; do not edit it by hand).
3. Check that both are in sync: `python3 scripts/sync_regions.py --check` (exits non-zero and shows the diff when `explant-web/regions.js` is stale).
4. Update this list, then rebuild and redeploy the Lambda image (the Dockerfile copies `regions.json`).

### Supported Crops

- Maize
- Wheat
- Rice
- Cotton
- Potato
- Tomato
- Soybean

Other AquaCrop-OSPy crops are rejected with `400`.

---

## Quick Start

### Prerequisites

- Docker
- AWS Account (Free Tier)
- AWS CLI configured

### Local Development

1. **Clone the repository**
```bash
git clone https://github.com/DiogoBenicio/Explant.git
cd Explant
```

2. **Install dependencies**
```bash
pip install -r requirements.txt
```

3. **Run locally**
```bash
python lambda_function.py
```

4. **Play the game (async stack)**

The page is served by nginx on the same origin as the gateway, so the client calls `/api/simulations` and follows the SSE stream with no CORS setup:

```bash
cp .env.example .env   # fill in the passwords (see "Serviços assíncronos")
docker compose up -d
# open http://localhost:8080/  (EXPLANT_HTTP_PORT)
```

- The local CORS proxy (`explant-web/proxy.py`, port 8001) is only for the old Lambda mode; the async client does not use it. A page opened through port 8001 can't reach `/api/simulations`, so it shows "API indisponível".
- The client waits up to 200 s for the final event. This limit sits just above `SIMULATION_SAGA_TIMEOUT_S` (180 s by default); if you raise the saga timeout, raise the client limit in `explant-web/app.js` too.

### Deployment

1. **Build Docker image**
```bash
docker buildx build \
  --platform linux/amd64 \
  --provenance=false \
  --sbom=false \
  --load \
  -t aquacrop-lambda:latest \
  .
```

2. **Push to ECR**
```bash
# Login to ECR
aws ecr get-login-password --region us-east-1 | \
  docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com

# Tag and push
docker tag aquacrop-lambda:latest <ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com/aquacrop-lambda:latest
docker push <ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com/aquacrop-lambda:latest
```

3. **Create Lambda Function**
```bash
aws lambda create-function \
  --function-name aquacrop-api \
  --package-type Image \
  --code ImageUri=<ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com/aquacrop-lambda@<DIGEST> \
  --role arn:aws:iam::<ACCOUNT_ID>:role/lambda-execution-role \
  --timeout 300 \
  --memory-size 1024 \
  --region us-east-1
```

4. **Create Function URL**
```bash
aws lambda create-function-url-config \
  --function-name aquacrop-api \
  --auth-type NONE \
  --cors AllowOrigins="*",AllowMethods="POST",AllowHeaders="content-type" \
  --region us-east-1
```

---

## Serviços assíncronos (docker compose)

Stack local com o gateway, o broker RabbitMQ, os bancos, o projector, o worker de clima (fonte Alerta Rio), o `explant-climate-worker` (série climática diária) e o `explant-simulation-worker` (saga da simulação com o AquaCrop). Só as fontes pendentes ficam no profile `pendente`.

### Pré-requisitos

- Docker ≥ 24
- Docker Compose v2 (`docker compose version`)

### Configuração

```bash
cp .env.example .env
```

Preencha no `.env`:

- Senhas do broker e dos bancos (`RABBITMQ_PASSWORD`, `EXPLANT_DB_*_PASSWORD`, `WEATHER_DB_PASSWORD`, `EXPLANT_DB_ADMIN_PASSWORD`): o compose recusa subir com elas vazias.
- Use senhas só alfanuméricas (ex.: `openssl rand -hex 24`): elas entram em URLs de conexão e caracteres como `@`, `/` ou `:` quebram o DSN.
- O init do banco (`services/explant-database/init`) só roda com o volume vazio. Trocar uma senha depois exige `docker compose down -v` (apaga os dados) ou `ALTER ROLE <papel> PASSWORD '...'` no banco.
- Fontes, quando for usar o profile `pendente`: `CEMADEN_EMAIL` e `CEMADEN_PASSWORD`, `INMET_TOKEN`. Vazio em credencial de fonte deixa a fonte em `sem_credencial`, sem coletar.
- `ANA_HIDROWEB_USER` e `ANA_HIDROWEB_PASSWORD` são opcionais.

### Subida

```bash
docker compose up -d
```

Sobe os 9 containers: nginx, gateway, broker, database, projector, weather-worker, weather-db, climate-worker e simulation-worker.

Para incluir os pendentes:

```bash
docker compose --profile pendente up -d
```

### Série climática diária (`explant-climate-worker`)

Consome o comando `climate.series.build` e responde `climate.series.ready` (um registro por dia, em ordem de data) ou `climate.series.failed`. Para cada dia usa as estações no raio (leitura em `leitura`) e, onde falta dado, a NASA POWER como reserva; a ET0 é a de Hargreaves, igual à da Lambda. Os valores da NASA ficam em cache por coordenada exata e dia: dado obtido até 90 dias após o dia é provisório e vale 24 h, e depois disso não expira.

- Limites do comando: `1981-01-01 ≤ inicio`, `fim` anterior ao dia de hoje em Brasília, no máximo 400 dias.
- Falha de negócio (`parametros_invalidos`, `clima_indisponivel` com `datas_ausentes`) é resultado `climate.series.failed`, sem retentativa. Payload fora do contrato vai à DLQ.

| Variável | Padrão | Efeito |
|---|---|---|
| `CLIMATE_RAIO_KM` | 30 | raio de busca de estações |
| `CLIMATE_COBERTURA_MIN_HORAS` | 20 | horas mínimas de observação para a estação cobrir o dia |
| `NASA_POWER_TIMEOUT_S` | 30 | timeout total da consulta à NASA POWER |

### Portas

| Porta | Serviço | Publicação |
|---|---|---|
| `EXPLANT_HTTP_PORT` (8080) | nginx (site e `/api/`) | todas as interfaces |
| `EXPLANT_DB_PORT` (5432) | banco principal | `127.0.0.1` |
| `WEATHER_DB_PORT` (5433) | banco de clima | `127.0.0.1` |
| `RABBITMQ_MANAGEMENT_PORT` (15672) | painel do RabbitMQ | `127.0.0.1` |

### Saúde

```bash
curl localhost:8080/api/health
curl -XPOST localhost:8080/api/health/pipeline
```

### Coleta de dados climáticos

O `explant-weather-worker` coleta observações de estações e publica as leituras na mensageria; o projector grava em `leitura`. As 6 fontes abaixo estão implementadas:

| Fonte | Acesso e credencial | Cadência padrão | Específico |
|---|---|---|---|
| Alerta Rio | XML público | `*/15 * * * *` | `ALERTARIO_URL` |
| SIBH / SP Águas | API pública, não documentada (pode mudar sem aviso) | `10 * * * *` | `SIBH_SKIP_OWNERS` (padrão `CEMADEN,ANA,INMET`) evita duplicar outras fontes; nível em cm |
| CEMADEN | PED: cadastro em https://sws.cemaden.gov.br/PED/; `CEMADEN_EMAIL` e `CEMADEN_PASSWORD` | `*/20 * * * *` | `CEMADEN_UFS` (vazio = todas as UFs) |
| INMET | token solicitado ao INMET (`INMET_TOKEN`); parceria INMET/Alerta Rio ainda pendente (`INMET_ALERTARIO_*`, desligada) | `15 * * * *` | `INMET_ORCAMENTO_S=540`: ~600 estações a 1 req/s fecham o ciclo em 2 execuções |
| ANA | telemetria pública; HidroWeb (`ANA_HIDROWEB_USER`/`_PASSWORD`) opcional | `5 * * * *` | `ANA_ORCAMENTO_S=540`, `ANA_JANELA_HORAS=24`; ~5,2 mil estações, varredura rotativa |
| FUNCEME | API pública, não documentada | `20 * * * *` | `FUNCEME_ORCAMENTO_S=540`; `FUNCEME_SKIP_INSTITUICOES` ignora instituições repassadas (ex.: INMET, para não duplicar a fonte INMET) |

Cada fonte tem três variáveis:

- `<FONTE>_ENABLED`: `true` liga a coleta e `false` desliga.
- `<FONTE>_CRON`: agenda da coleta, em formato cron.
- `<FONTE>_RATE_POR_S`: limite de requisições por segundo para a fonte.

Duas variáveis são opcionais; vazias ou ausentes, valem o padrão:

- `<FONTE>_JANELA_HORAS`: quantas horas de observações cada coleta considera. Inteiro ≥ 1; padrão é o valor de `WEATHER_JANELA_HORAS` (6 no `.env.example`).
- `<FONTE>_ORCAMENTO_S`: prazo, em segundos, para a coleta da fonte. Inteiro > 60, porque os 60 s finais são reservados para gravar o resultado; padrão sem prazo.

Valor fora da regra (não numérico, abaixo do mínimo) faz o worker falhar na partida, nomeando só a variável.

Depois de mudar o `.env`, recrie o worker: `docker compose up -d explant-weather-worker`.

Credenciais ficam vazias no `.env.example`, para você preencher: `CEMADEN_EMAIL` e `CEMADEN_PASSWORD`, `INMET_TOKEN`, e `ANA_HIDROWEB_USER` e `ANA_HIDROWEB_PASSWORD` (opcionais). Fonte sem credencial fica em `sem_credencial`, sem coletar.

**Circuit breaker:** depois de `WEATHER_CB_LIMITE` falhas seguidas (padrão 5), a fonte pausa por `WEATHER_CB_PAUSA_MIN` minutos (padrão 15). O estado fica em `clima.fonte_estado`, então sobrevive a reinícios.

**Retenção:** `WEATHER_RETENCAO_DIAS` (padrão 730) define quantos dias de dados climáticos ficam no banco de clima. A rotina diária apaga as partições mais antigas.

**Saúde das fontes:**

```bash
# última execução de cada fonte (banco principal, usuário e banco padrão)
docker compose exec explant-database psql -U explant_admin -d explant \
  -c "SELECT fonte, status, ultimo_sucesso FROM leitura.fonte_saude;"

# falhas consecutivas e pausa do circuit breaker (banco de clima, usuário e banco padrão)
docker compose exec explant-weather-db psql -U explant_weather -d explant_weather \
  -c "SELECT fonte, falhas_consecutivas, pausa_ate FROM clima.fonte_estado;"
```

O projector precisa estar no ar para as mensagens saírem da outbox. Com ele parado, as leituras ficam acumuladas e chegam ao `leitura` quando ele voltar.

### Consulta de dados climáticos

A borda expõe cinco rotas `GET`, somente leitura, sobre a projeção `leitura` (o gateway lê o que o projector gravou). Todas passam pelo limite de 60 req/min por IP da borda (acima disso, 429).

| Rota | Parâmetros | Resposta |
|---|---|---|
| `/api/sources` | nenhum | `itens`: `id`, `nome`, `habilitada`, `status`, `ultimo_sucesso` |
| `/api/stations` | `fonte`, `uf` (opcionais); `limit` (1 a 500, padrão 100); `offset` (0 a 10.000.000) | `total` e `itens` (`fonte`, `codigo`, `nome`, `lat`, `lon`, `uf`, `ultima_hora`) |
| `/api/stations/nearest` | `lat` (-90 a 90) e `lon` (-180 a 180) obrigatórios; `raio_km` (> 0 e até 200, padrão 30); `limit` (1 a 50, padrão 10) | `itens` como acima, mais `distancia_km`, do mais perto ao mais longe |
| `/api/observations` | `fonte`, `estacao`, `inicio`, `fim` obrigatórios (ISO-8601 em UTC; `fim` > `inicio`, intervalo de até 31 dias) | `fonte`, `estacao` e `itens` por hora (chuva, temperatura, umidade, pressão, vento, radiação, nível, vazão, `qualidade`, `completa`) |
| `/api/observations/latest` | `fonte`, `uf` (opcionais); `lat` e `lon` juntos, com `raio_km` opcional (exige `lat` e `lon`; padrão 30) | `itens` com a última observação de cada estação; o corte é de 500 estações, antes de buscar a observação |

Toda resposta traz `atualizado_em` (última atualização de `leitura.fonte_saude`). Variável sem medida vem `null`. Para `+` no fuso, use `%2B` na URL.

Erros, sempre em JSON `{"error": "..."}`:

- `400`: parâmetro ausente ou fora da regra (a mensagem diz qual).
- `404`: rota inexistente, ou estação sem cadastro e sem observação em `/api/observations`.
- `503`: a consulta passou de 2 s (`statement_timeout`) e foi cancelada; tente de novo com filtro mais estreito.

```bash
curl -s "http://localhost:8080/api/sources"
curl -s "http://localhost:8080/api/stations?uf=RJ&limit=5"
curl -s "http://localhost:8080/api/stations/nearest?lat=-22.9&lon=-43.2&raio_km=20&limit=3"
curl -s "http://localhost:8080/api/observations?fonte=alertario&estacao=1&inicio=2026-12-16T00:00:00Z&fim=2026-12-16T12:00:00Z"
curl -s "http://localhost:8080/api/observations/latest?fonte=alertario&uf=RJ"
```

A documentação interativa (`/api/docs` e `/api/openapi.json`) fica desligada por padrão; `EXPLANT_API_DOCS=true` no `.env` a liga (recrie o gateway: `docker compose up -d explant-gateway-api`).

### Simulação assíncrona

A borda aceita a simulação de forma assíncrona. O pedido volta na hora com um `id`, e o resultado chega por eventos (SSE) ou por consulta. O `explant-simulation-worker` orquestra a saga: pede a série diária ao `explant-climate-worker`, roda o AquaCrop (o mesmo modelo da Lambda) e publica o desfecho. A Lambda continua no ar sem mudança.

| Rota | Resposta |
|---|---|
| `POST /api/simulations` | `202` com `{"id": "<uuid>"}`; `400` com `{"error": "..."}` (e `regioes_validas`, `culturas_validas` ou `formato` quando cabe) |
| `GET /api/simulations/{id}` | `200` com `id`, `status`, `transicoes`, `resultado` e `erro`; `404` para id desconhecido |
| `GET /api/simulations/{id}/events` | stream SSE até o desfecho; `404` para id desconhecido |

O corpo do `POST` usa os mesmos campos da Lambda (`regiao`, `dt_i`, `dt_f`, `daily`, `agua`, `crop`), com as mesmas regras e mensagens, mais estes limites:

- `regiao` precisa ser inteiro JSON (texto, decimal ou booleano dão 400);
- `dt_i` a partir de 1981-01-01, `dt_f` anterior a hoje no horário de Brasília e no máximo 400 dias (inclusivos);
- corpo que não é objeto JSON dá `{"error": "JSON inválido"}`.

Status: `recebida` → `clima_solicitado` → `simulando` → `concluida` ou `falhou`. A falha traz `motivo`: `parametros_invalidos`, `clima_indisponivel` (com `datas_ausentes`), `tempo_esgotado` ou `erro_interno`. Toda simulação termina em até `SIMULATION_SAGA_TIMEOUT_S`, contados do pedido. Se o worker estiver fora do ar, o gateway responde `falhou` com `tempo_esgotado` depois desse prazo mais 30 s.

Eventos SSE (o `id` é o número da transição, e o `Last-Event-ID` da reconexão evita repetir eventos):

```text
event: status
id: 2
data: {"status": "clima_solicitado"}

event: completed
id: 4
data: {"crescimento": [...], "solo": {...}}

event: failed
id: 4
data: {"error": "...", "motivo": "clima_indisponivel", "datas_ausentes": ["2025-01-02"]}
```

A cada 15 s sai um comentário de vida (`: vida`). A conexão fecha no evento final ou no prazo da saga mais 30 s.

```bash
ID=$(curl -s -X POST http://localhost:8080/api/simulations -H 'Content-Type: application/json' \
  -d '{"regiao": 60, "dt_i": "2024-10-15", "dt_f": "2025-03-15", "daily": true, "agua": "FC", "crop": "Maize"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
curl -N "http://localhost:8080/api/simulations/$ID/events"
curl -s "http://localhost:8080/api/simulations/$ID"
```

| Variável | Padrão | Efeito |
|---|---|---|
| `SIMULATION_SAGA_TIMEOUT_S` | 180 | prazo da saga, contado do pedido (worker e gateway) |
| `SIMULATION_CONCORRENCIA` | 2 | processos do AquaCrop em paralelo (e prefetch da fila `simulation.events`) |
| `SIMULATION_MAX_EM_ANDAMENTO_POR_IP` | 3 | simulações não finais por IP; acima disso, o `POST` responde 429 |
| `SIMULATION_SSE_MAX_CONEXOES` | 200 | conexões SSE abertas por réplica do gateway; acima disso, 503 (a borda também limita 10 por IP, 429) |

Saga, projeção e recibo do pedido ficam 7 dias.

### Testes

Os testes rodam em container de teste (Python 3.12), na rede do compose, sem instalar nada no host. A imagem de teste leva a tag `:teste` (a de execução leva `:runtime`). Suítes: biblioteca `explant-shared` (a imagem de qualquer serviço a carrega em `/srv/explant-shared/tests`), `explant-gateway-api`, `explant-projector-worker` e `explant-climate-worker`.

**Unitários** (não precisam do stack):

```bash
export EXPLANT_BUILD_TARGET=teste
R="docker compose run --rm --build --no-deps --user $(id -u):$(id -g)"
$R explant-gateway-api pytest -p no:cacheprovider /srv/explant-shared/tests -m "not integracao"   # biblioteca
$R explant-gateway-api pytest -p no:cacheprovider -m "not integracao"                              # gateway
$R explant-projector-worker pytest -p no:cacheprovider -m "not integracao"                         # projector (sem unitários: tudo é integração)
```

**Integração** (marcador `integracao`; exigem o banco e o broker do compose de pé). Variáveis lidas pelos testes, todas com prefixo `TESTE_`:

| Variável | Usada por | Valor |
|---|---|---|
| `TESTE_AMQP_URL` | as três suítes | `amqp://<RABBITMQ_USER>:<RABBITMQ_PASSWORD>@explant-mensageria-broker:5672/` |
| `TESTE_PG_DSN` | biblioteca | papel admin (cria e apaga schemas próprios `teste*` e `t_consumidor*`) |
| `TESTE_PG_GATEWAY_DSN` | gateway | papel `explant_gateway` |
| `TESTE_PG_PROJECTOR_DSN` | gateway e projector | papel `explant_projector` |

Os testes do projector e do gateway fazem o papel do projector e recriam `leitura.pings`: pare o projector real antes e religue depois.

```bash
docker compose up -d
docker compose stop explant-projector-worker
set -a; . ./.env; set +a
BD="@explant-database:5432/${EXPLANT_DB_NAME:-explant}"
export EXPLANT_BUILD_TARGET=teste
R="docker compose run --rm --build --no-deps --user $(id -u):$(id -g)
  -e TESTE_AMQP_URL=amqp://${RABBITMQ_USER:-explant}:${RABBITMQ_PASSWORD}@explant-mensageria-broker:5672/
  -e TESTE_PG_DSN=postgresql+asyncpg://${EXPLANT_DB_ADMIN_USER:-explant_admin}:${EXPLANT_DB_ADMIN_PASSWORD}$BD
  -e TESTE_PG_GATEWAY_DSN=postgresql+asyncpg://explant_gateway:${EXPLANT_DB_GATEWAY_PASSWORD}$BD
  -e TESTE_PG_PROJECTOR_DSN=postgresql+asyncpg://explant_projector:${EXPLANT_DB_PROJECTOR_PASSWORD}$BD"
$R explant-gateway-api pytest -p no:cacheprovider /srv/explant-shared/tests -m integracao   # biblioteca
$R explant-projector-worker pytest -p no:cacheprovider -m integracao                        # projector
$R explant-gateway-api pytest -p no:cacheprovider -m integracao                             # gateway
unset EXPLANT_BUILD_TARGET
docker compose up -d --build explant-projector-worker
```

**Climate-worker** (suíte `explant-climate-worker`): a integração usa `TESTE_PG_CLIMATE_DSN` (papel `explant_climate`), `TESTE_PG_PROJECTOR_DSN` e `TESTE_AMQP_URL`. O `test_fluxo.py` disputa a fila `climate.commands` com o worker real: pare-o antes e religue depois.

```bash
docker compose stop explant-climate-worker
$R explant-climate-worker pytest -p no:cacheprovider -m integracao   # com o $R e as variáveis TESTE_* acima, mais TESTE_PG_CLIMATE_DSN
docker compose up -d --build --no-deps explant-climate-worker
```

Equivalência com a Lambda (carrega `proj-lambda/lambda_function.py` por volume, com stubs de `requests`, `pandas` e `aquacrop`; sem `LAMBDA_DIR` o teste pula):

```bash
EXPLANT_BUILD_TARGET=teste docker compose run --rm --no-deps --user "$(id -u):$(id -g)" -v "$PWD/proj-lambda:/lambda:ro" -e LAMBDA_DIR=/lambda explant-climate-worker pytest -p no:cacheprovider tests/test_equivalencia_lambda.py
```

A imagem `:teste` copia `tests/` no build: teste novo exige `--build` ou volume.

**Resiliência do broker** (para o RabbitMQ no meio do teste da outbox e religa; precisa do stack de pé e do host, porque o container de teste não alcança o socket do Docker):

```bash
services/scripts/teste-resiliencia.sh [segundos_parado=30]
```

O gateway fica `unhealthy` enquanto o broker está parado e volta sozinho.

### Seguir um pedido

Cada resposta do gateway devolve o cabeçalho `X-Correlation-ID`. O nginx repassa o do cliente ou, se ele não mandar, envia o `$request_id` ao gateway. Filtre os logs do gateway e do projector por ele:

```bash
CID=$(curl -s -i -XPOST localhost:8080/api/health/pipeline | grep -i x-correlation-id | tr -d '\r' | awk '{print $2}')
docker compose logs --no-color explant-gateway-api explant-projector-worker | grep "$CID"
```

Aparecem `publicada` (gateway), `processada` (projector) e `requisicao` (gateway).

## Usage Examples

### JavaScript/TypeScript

```javascript
fetch('https://your-function-url.lambda-url.us-east-1.on.aws/', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json'
  },
  body: JSON.stringify({
    regiao: 60,
    dt_i: "2024-10-15",
    dt_f: "2025-03-15",
    daily: false,
    agua: "FC",
    crop: "Maize"
  })
})
.then(response => response.json())
.then(data => console.log(data));
```

### Python

```python
import requests

response = requests.post(
    'https://your-function-url.lambda-url.us-east-1.on.aws/',
    json={
        "regiao": 60,
        "dt_i": "2024-10-15",
        "dt_f": "2025-03-15",
        "daily": False,
        "agua": "FC",
        "crop": "Maize"
    }
)

print(response.json())
```

---

## Understanding Results

### Water Use Efficiency (`efic`)
- **> 2.0 kg/m³**: Excellent efficiency
- **1.5 - 2.0 kg/m³**: Good efficiency
- **< 1.5 kg/m³**: Low efficiency (possible water stress)

### Water Stress (`stress`)
- **< 50 mm**: Minimal stress
- **50-150 mm**: Moderate stress
- **> 150 mm**: Severe stress (compromised yield)

### Yield (`prod`)
Typical good yields:
- **Maize**: 8-12 ton/ha
- **Wheat**: 4-6 ton/ha
- **Rice**: 6-9 ton/ha

---

## Architecture

```
┌─────────────┐
│   Client    │
└──────┬──────┘
       │ HTTP POST
       ▼
┌─────────────────────┐
│  Lambda Function    │
│  (Python 3.11)      │
└──────┬──────────────┘
       │
       ├─► NASA POWER API (Climate Data)
       │
       ├─► AquaCrop Model (Simulation)
       │
       └─► [Future] DynamoDB (Cache)
```

---

## Future Enhancements

- [ ] DynamoDB caching for climate data
- [ ] Multi-year climate projections
- [ ] Irrigation schedule optimization
- [ ] Fertilization recommendations
- [ ] Pest and disease risk assessment
- [ ] Economic analysis module
- [ ] Mobile app integration

---

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

---

## Authors

- **Otavio Augusto** – [@otavioarj](https://github.com/otavioarj)
- **Daniela Benicio** – [@danielabenicio](https://github.com/danielabenicio)

---

## License

Copyright (C) 2025 Otavio Augusto and Daniela Benicio

This project is licensed under the GPL-3.0 License - see the [LICENSE](LICENSE) file for details.

---

## Acknowledgments

- **FAO AquaCrop**: For the crop-water model
- **NASA POWER**: For climate data API
- **AquaCrop-OSPy**: Python implementation by Tim Foster et al.


---

## References

- [AquaCrop-OSPy Documentation](https://aquacropos.github.io/aquacrop/)
- [FAO AquaCrop](http://www.fao.org/aquacrop/)
- [NASA POWER API](https://power.larc.nasa.gov/)

---
