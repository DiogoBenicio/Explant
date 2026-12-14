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

Stack local com o gateway, o broker RabbitMQ, o banco e o projector. Os workers de fontes climáticas ficam no profile `pendente`.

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

Sobe o nginx, o gateway, o broker, o banco e o projector.

Para incluir os workers pendentes:

```bash
docker compose --profile pendente up -d
```

### Portas

| Porta | Serviço | Publicação |
|---|---|---|
| `EXPLANT_HTTP_PORT` (8080) | nginx (site e `/api/`) | todas as interfaces |
| `EXPLANT_DB_PORT` (5432) | banco principal | `127.0.0.1` |
| `WEATHER_DB_PORT` (5433) | banco de clima (profile `pendente`) | `127.0.0.1` |
| `RABBITMQ_MANAGEMENT_PORT` (15672) | painel do RabbitMQ | `127.0.0.1` |

### Saúde

```bash
curl localhost:8080/api/health
curl -XPOST localhost:8080/api/health/pipeline
```

### Testes

Os testes rodam em container de teste (Python 3.12), na rede do compose, sem instalar nada no host. A imagem de teste leva a tag `:teste` (a de execução leva `:runtime`). Três suítes: biblioteca `explant-shared` (a imagem de qualquer serviço a carrega em `/srv/explant-shared/tests`), `explant-gateway-api` e `explant-projector-worker`.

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
