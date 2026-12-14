# Integração de Fontes Climáticas e Hidrológicas — Arquitetura de Microsserviços com Mensageria

**Projeto:** Explant
**Data:** 08/12/2026
**Status:** Proposta técnica (pré-OpenSpec)
**Público:** idealizadores, time de produto e engenharia

---

## 1. Resumo executivo

Hoje o Explant usa uma única fonte climática (NASA POWER, resolução de ~0,5°, só histórico) e 21 regiões fixas. Para virar um produto agrícola sério (simulação por fazenda, recomendação de irrigação, janela de plantio e alertas), precisamos de **dados locais, recentes e previstos**.

A proposta é criar uma **plataforma de dados climáticos e hidrológicos** que:

1. **Coleta** dados de várias fontes: Open-Meteo, OpenWeather, INMET, CEMADEN, ANA, SIBH (SP), FUNCEME (CE), Alerta Rio, NASA POWER e outras APIs governamentais.
2. **Normaliza** tudo num modelo único de observação, com controle de qualidade.
3. **Distribui** os dados por **mensageria (eventos)** para microsserviços independentes: simulação AquaCrop, alertas, notificação por WhatsApp e API pública.
4. **Responde** à pergunta central do produto: *"qual o clima (passado, presente e previsto) neste ponto da minha fazenda?"*

> **Status da implementação:** os conectores das estações governamentais (INMET, CEMADEN, ANA, SIBH, FUNCEME, Alerta Rio) **já foram implementados pelo time**, fora deste repositório. Este documento passa a servir como referência de arquitetura para **integrar** esses conectores à mensageria e à simulação. As observações sobre acesso das seções 3.2 e 3.4 continuam valendo como registro de riscos operacionais (tokens, quedas, mudanças de API).

> **Nota sobre o nome:** "FUNCENE" foi interpretado como **FUNCEME** (Fundação Cearense de Meteorologia e Recursos Hídricos). Se a intenção era outra instituição, ajustar a seção 3.

---

## 2. Por que várias fontes

| Necessidade do produto | Limitação de uma fonte única | O que a combinação resolve |
|---|---|---|
| Clima na fazenda, não na região | NASA POWER e reanálises têm grade grossa (~10–50 km) | Estações próximas (INMET, CEMADEN, FUNCEME, SIBH) corrigem o dado de grade |
| Decisão para a safra atual | Histórico não prevê o futuro | Previsão (Open-Meteo, OpenWeather) + histórico |
| Irrigação diária | Precisa de chuva observada ontem e ET0 de hoje | Pluviômetros em tempo quase real + ET0 calculada |
| Alertas (chuva forte, seca, cheia) | Dados agregados chegam tarde | CEMADEN (10 min), Alerta Rio (5 min), ANA telemetria |
| Confiabilidade | APIs governamentais caem ou mudam sem aviso | Redundância: se uma fonte falha, outra cobre |

---

## 3. Catálogo de fontes

Legenda de confiança da informação: ✅ confirmado em documentação oficial · ⚠️ parcialmente confirmado / a validar · ❓ sem documentação pública de API encontrada.

### 3.1 Fontes globais (grade / modelo)

| Fonte | Tipo de dado | Cobertura / resolução | Acesso | Uso comercial | Confiança |
|---|---|---|---|---|---|
| **Open-Meteo** | Previsão (até 16 dias), histórico (reanálise ERA5 desde 1940), previsão sazonal, **ET0 FAO-56**, umidade do solo | Global, ~1–11 km conforme o modelo | REST/JSON, sem chave no plano gratuito | **Plano gratuito é só para uso não comercial**; produto pago exige assinatura da API comercial | ✅ |
| **OpenWeather** | Atual, previsão horária/diária (One Call 3.0), histórico; **Agro API** (polígonos de talhão, NDVI, solo) | Global | REST/JSON, chave obrigatória | Cota gratuita limitada, depois cobrança por chamada | ✅ |
| **NASA POWER** (já em uso) | Histórico diário agroclimático (temperatura, chuva, radiação) | Global, ~0,5° | REST/JSON, sem chave | Livre, com citação | ✅ |

**Recomendação:** usar o **Open-Meteo** como fonte principal de grade (previsão + histórico + ET0 pronta no padrão FAO, o mesmo do AquaCrop), o **NASA POWER** como redundância de histórico e o **OpenWeather Agro** como opção para talhões e NDVI. Orçar desde o início a licença comercial do Open-Meteo.

### 3.2 Fontes governamentais brasileiras (estações)

| Fonte | Órgão | Tipo de dado | Cobertura | Acesso conhecido | Confiança |
|---|---|---|---|---|---|
| **INMET** | MAPA | Estações automáticas: temperatura, umidade, chuva, radiação, vento (horário) | Nacional, ~600 estações automáticas | API de estações com **token** (solicitação ao INMET); dados brutos sem consistência, falhas como `9999`/`null`; histórico online de 90 dias | ⚠️ |
| **CEMADEN** | MCTI | Pluviômetros automáticos (alta frequência), umidade do solo, hidrológicas | Nacional, ~2.700 pluviômetros ativos (municípios monitorados) | **PED** (Plataforma de Entrega de Dados): cadastro com login e senha gera **token temporário**; lista de estações via serviço web | ⚠️ |
| **ANA** | MIDR | Chuva, nível e vazão de rios (telemetria e séries históricas) | Nacional, milhares de estações | **HidroWebService** (REST com Swagger, substitui desde 2023 o SOAP `ServiceANA.asmx`); séries históricas no HidroWeb | ✅ |
| **SIBH** | DAEE / SP Águas (SP) | Pluviométricos, fluviométricos e piezométricos | Estado de SP | O sistema usa API REST internamente, mas **sem documentação pública**; será preciso negociar acesso com o órgão | ❓ |
| **FUNCEME** | Governo do Ceará | Chuva diária de ~550 postos (rede com voluntários), previsão sazonal do semiárido | Ceará | Dados publicados no portal (calendário de chuvas); **sem API documentada**, então será preciso consultar o órgão ou extrair do portal | ❓ |
| **Alerta Rio** | Prefeitura do Rio | Chuva a cada 5 min (33 estações), estágios de alerta | Município do Rio de Janeiro | Metadados das estações em serviço ArcGIS REST público (Geo-Rio); dados também visíveis no mapa do INMET (parceria) | ⚠️ |

### 3.3 Outras fontes governamentais e abertas recomendadas

| Fonte | Para quê | Observação |
|---|---|---|
| **CPTEC/INPE** | Previsão numérica regional, produtos de seca | Serviços web legados (XML); verificar disponibilidade |
| **Embrapa AgroAPI** (ClimAPI, SATVeg e outras) | Clima agrícola, NDVI, termos agronômicos | Plataforma de APIs da Embrapa, com planos de acesso |
| **ZARC / MAPA** (dados abertos) | Zoneamento de risco climático por município, cultura e solo | Base para a funcionalidade "Janela de Plantio" |
| **SoilGrids (ISRIC)** | Propriedades do solo por coordenada | Substitui o solo fixo por região do AquaCrop |
| **MapBiomas** | Uso e cobertura do solo | Contexto do talhão e relatórios ESG |
| **IBGE** (API de localidades) | Municípios e códigos geográficos | Chave comum para cruzar fontes |

### 3.4 Perfil técnico das fontes (impacto na arquitetura)

| Característica | Implicação |
|---|---|
| Autenticações diferentes (sem chave, API key, token temporário, cadastro manual) | Cada conector gerencia o próprio segredo (AWS Secrets Manager) e a renovação de token |
| Formatos diferentes (JSON, XML/SOAP, CSV, HTML) | Conector isolado por fonte, com saída num modelo canônico |
| Códigos de falha próprios (`-999` na NASA, `9999`/`null` no INMET) | Serviço de qualidade obrigatório antes de qualquer consumo |
| Frequências diferentes (5 min a diária) | Agendamento por fonte, não um job único |
| Disponibilidade instável (APIs governamentais) | Retentativas com backoff, *circuit breaker*, fila de mensagens mortas (DLQ) e cache |
| Fontes sem API pública (SIBH, FUNCEME) | Fase posterior, depois de acordo formal com o órgão |

---

## 4. Arquitetura proposta

### 4.1 Visão geral

```
                    ┌───────────────────────── AGENDAMENTO ─────────────────────────┐
                    │  EventBridge Scheduler (1 regra por fonte e frequência)       │
                    └───────┬──────────┬──────────┬──────────┬──────────┬───────────┘
                            ▼          ▼          ▼          ▼          ▼
  CONECTORES     ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
  (1 por fonte)  │Open-Meteo│ │  INMET   │ │ CEMADEN  │ │   ANA    │ │ ... (N)  │
                 └────┬─────┘ └────┬─────┘ └────┬─────┘ └────┬─────┘ └────┬─────┘
                      └────────────┴─────┬──────┴────────────┴────────────┘
                                         ▼   evento: observation.raw
                         ┌──────────────────────────────────┐
                         │   BARRAMENTO DE EVENTOS          │
                         │   (Amazon EventBridge)           │
                         └──┬──────────────┬─────────────┬──┘
                            ▼              ▼             ▼
                     ┌────────────┐  ┌───────────┐  ┌──────────────┐
                     │ Qualidade  │  │ Data lake │  │ Registro de  │
                     │ (QC/dedup) │  │ bruto (S3)│  │ estações     │
                     └─────┬──────┘  └───────────┘  └──────────────┘
                           ▼  evento: observation.validated
                ┌──────────┴───────────┬──────────────────┬───────────────────┐
                ▼                      ▼                  ▼                   ▼
        ┌──────────────┐      ┌───────────────┐   ┌───────────────┐   ┌──────────────┐
        │ Armazenamento│      │   Alertas     │   │  Simulação    │   │  Notificação │
        │ (S3 Parquet +│      │ (regras e     │──►│  AquaCrop     │   │  (WhatsApp,  │
        │  DynamoDB)   │      │  limiares)    │   │  (existente)  │   │  push, e-mail)│
        └──────┬───────┘      └───────┬───────┘   └───────────────┘   └──────▲───────┘
               ▼                      └───── evento: alert.raised ───────────┘
        ┌──────────────┐
        │ API Climática│◄── apps, simulação, parceiros (REST)
        │ (consulta    │
        │  por ponto)  │
        └──────────────┘
```

### 4.2 Microsserviços

| Serviço | Responsabilidade | Entrada | Saída |
|---|---|---|---|
| **connector-\<fonte\>** (um por fonte) | Autenticar, buscar, converter para o modelo canônico, publicar | Agendamento | `observation.raw`, `forecast.raw` |
| **quality-service** | Remover códigos de falha, checar faixas físicas, eliminar duplicatas, marcar suspeitos | `observation.raw` | `observation.validated`, `observation.rejected` |
| **station-registry** | Catálogo único de estações (fonte, código, coordenadas, variáveis, status), com índice geográfico | `station.discovered` | Consulta de estações próximas |
| **storage-service** | Gravar a série histórica (S3/Parquet) e as leituras recentes (DynamoDB) | `observation.validated` | Dados consultáveis |
| **climate-api** | Clima por coordenada: combina estações próximas com a grade e entrega série diária pronta para o AquaCrop | REST | JSON |
| **alert-service** | Avaliar regras (chuva > X mm/h, dias sem chuva, rio acima da cota, previsão de geada) por fazenda | `observation.validated`, `forecast.updated` | `alert.raised` |
| **simulation-service** | A Lambda AquaCrop atual, alimentada pela `climate-api` em vez de chamar a NASA diretamente | REST / `simulation.requested` | `simulation.completed` |
| **notification-service** | Entregar alertas e recomendações por WhatsApp, push ou e-mail, conforme a preferência do usuário | `alert.raised`, `simulation.completed` | Mensagens |

### 4.3 Eventos (contratos de mensageria)

| Evento | Produtor | Consumidores | Conteúdo principal |
|---|---|---|---|
| `observation.raw` | Conectores | quality, data lake | Observação canônica não validada |
| `observation.validated` | quality | storage, alertas | Observação com indicador de qualidade |
| `observation.rejected` | quality | monitoramento | Observação e motivo da rejeição |
| `forecast.updated` | Conectores de previsão | storage, alertas | Previsão por ponto e horizonte |
| `station.discovered` | Conectores | station-registry | Metadados da estação |
| `alert.raised` | alertas | notificação | Fazenda, tipo, severidade, mensagem |
| `simulation.requested` / `simulation.completed` | API / simulação | simulação / notificação | Parâmetros / resultado |
| `source.health` | Conectores | monitoramento | Latência, falhas, último sucesso |

Todos os eventos seguem um envelope comum (formato CloudEvents):

```json
{
  "specversion": "1.0",
  "type": "br.explant.observation.validated",
  "source": "quality-service",
  "id": "8f1c…",
  "time": "2026-12-08T13:00:00Z",
  "datacontenttype": "application/json",
  "data": { "...": "modelo canônico abaixo" }
}
```

### 4.4 Modelo canônico de observação

```json
{
  "source": "inmet",
  "station_id": "inmet:A507",
  "lat": -18.917,
  "lon": -48.256,
  "elevation_m": 869,
  "variable": "precipitation",
  "value": 12.4,
  "unit": "mm",
  "aggregation": "sum",
  "period_start": "2026-12-08T12:00:00Z",
  "period_end": "2026-12-08T13:00:00Z",
  "quality": "valid",
  "ingested_at": "2026-12-08T13:04:12Z",
  "raw_ref": "s3://explant-raw/inmet/2026/12/08/A507-13.json"
}
```

**Variáveis padronizadas (com unidade fixa):** `precipitation` (mm), `temp_max` / `temp_min` / `temp_mean` (°C), `relative_humidity` (%), `solar_radiation` (MJ/m²/dia), `wind_speed` (m/s), `et0` (mm/dia), `soil_moisture` (m³/m³), `river_level` (cm), `river_discharge` (m³/s), `alert_stage` (texto).

Regras: todo horário em UTC; a unidade é convertida no conector; o dado bruto original sempre fica guardado (`raw_ref`) para auditoria e reprocessamento.

### 4.5 Fusão de dados (o diferencial técnico)

Para cada coordenada de fazenda, a `climate-api` monta a série diária assim:

1. **Chuva:** a média ponderada pelo inverso da distância das estações validadas num raio configurável (por exemplo, 15 km). Sem estações próximas, usa a grade (Open-Meteo, depois NASA POWER).
2. **Temperatura e radiação:** grade corrigida pelo viés da estação mais próxima, quando houver.
3. **ET0:** calculada pelo método FAO-56 Penman-Monteith quando houver dados completos. Substitui a fórmula simplificada de Hargreaves usada hoje, ganhando precisão no AquaCrop.
4. **Previsão:** emendada ao final da série observada, para simular a safra em andamento.
5. **Rastreabilidade:** cada valor informa a fonte usada, para explicar o resultado ao produtor e ao parceiro.

---

## 5. Escolhas de tecnologia

### 5.1 Recomendação: serverless na AWS

Mantém a linha atual do projeto (Lambda, ECR, nível gratuito) e escala com o uso.

| Componente | Serviço AWS | Motivo |
|---|---|---|
| Agendamento | EventBridge Scheduler | Uma regra por fonte, sem servidor |
| Barramento de eventos | **Amazon EventBridge** | Roteamento por tipo de evento, filtros, arquivamento e *replay* |
| Filas por consumidor | **Amazon SQS** (+ DLQ) | Isola consumidores, absorve picos, guarda o que falhou |
| Conectores e serviços | **AWS Lambda** (Python 3.11) | Mesma stack do backend atual |
| Histórico | **S3** (Parquet particionado por fonte e data) + **Athena** | Barato para grandes volumes, consultas SQL |
| Leituras recentes e cache | **DynamoDB** | Acesso rápido por estação e ponto; resolve o TODO de cache do código atual |
| Segredos | Secrets Manager | Tokens do INMET, CEMADEN, ANA e OpenWeather |
| API | API Gateway (HTTP API) + Cognito | Autenticação de clientes e parceiros |
| Observabilidade | CloudWatch (métricas, alarmes, logs) | Saúde de cada fonte |
| Infraestrutura como código | AWS CDK (Python) | Reprodutível; hoje o deploy é manual |

### 5.2 Alternativa portátil (fora da AWS)

Para não depender de um provedor: conectores em contêineres (Python), **RabbitMQ** (ou **Apache Kafka**, se o volume crescer muito) como mensageria, **PostgreSQL + TimescaleDB** para séries temporais e orquestração em Kubernetes ou Docker Compose. O custo operacional é maior, por isso só se justifica se houver exigência de nuvem própria ou de um parceiro.

### 5.3 Padrões de resiliência obrigatórios

- **Idempotência:** a chave `(source, station_id, variable, period_start)` impede duplicatas no reprocessamento.
- **Retentativa com backoff exponencial** e **circuit breaker** por fonte.
- **DLQ** em toda fila, com alarme.
- **Reprocessamento:** o arquivo de eventos e o data lake bruto permitem refazer a normalização quando uma regra de qualidade mudar.
- **Degradação controlada:** se as estações falharem, a `climate-api` cai para a grade e informa isso na resposta.

---

## 6. Roadmap sugerido

| Fase | Duração estimada | Entregas | Fontes |
|---|---|---|---|
| **0. Fundação** | 2–3 semanas | CDK, barramento, filas, modelo canônico, quality-service, data lake, monitoramento | — |
| **1. Grade e previsão** | 2–3 semanas | `climate-api` por coordenada; simulação AquaCrop passa a usar a API; previsão emendada | Open-Meteo, NASA POWER |
| **2. Estações governamentais** ✅ conectores já implementados | 1–2 semanas (integração) | Adaptar os conectores existentes ao modelo canônico e aos eventos, registro de estações, fusão de chuva, ET0 Penman-Monteith | INMET, ANA, CEMADEN, SIBH, FUNCEME, Alerta Rio |
| **3. Alertas** | 2–3 semanas | Regras por fazenda, notificação por WhatsApp | CEMADEN, ANA, previsão |
| **4. Fontes complementares** | Contínua | Conectores conforme os pilotos comerciais | OpenWeather Agro, CPTEC/INPE, outras redes estaduais |
| **5. Dados agronômicos** | 3–4 semanas | Solo por coordenada, ZARC, NDVI | SoilGrids, ZARC, Embrapa |

Regra para a fase 4: só integrar uma fonte nova quando houver cliente ou piloto naquela região, priorizando onde estiverem os primeiros consultores e cooperativas.

---

## 7. Riscos e mitigações

| Risco | Impacto | Mitigação |
|---|---|---|
| **Licença do Open-Meteo:** o plano gratuito é só para uso não comercial | Alto (jurídico) | Contratar a API comercial antes do lançamento pago |
| Fontes governamentais sem API documentada (SIBH, FUNCEME) | Médio | Ofício ou acordo de cooperação técnica com o órgão; não depender de extração de páginas (*scraping*) em produção |
| Mudança ou queda de API governamental (ex.: ANA trocou o SOAP pelo REST em 2023) | Médio | Conector isolado, testes de contrato, alarme de saúde por fonte, redundância por grade |
| Dados brutos sem consistência (INMET avisa explicitamente) | Alto (qualidade da simulação) | quality-service com regras físicas e comparação entre estações vizinhas |
| Tokens temporários e cadastros manuais (CEMADEN, INMET) | Baixo | Renovação automática, segredos centralizados |
| Termos de uso e atribuição das fontes | Médio | Registro de licença por fonte; página de créditos no app; revisão jurídica |
| Custo com crescimento de chamadas | Médio | Cache em DynamoDB, coleta por estação (não por usuário), consultas no data lake |

---

## 8. Próximos passos

1. **Trazer os conectores governamentais já implementados** para este repositório (ou referenciar o repositório deles) e mapear a saída de cada um para o modelo canônico da seção 4.4.
2. **Formalizar o acesso das fontes sem API pública** (SIBH, FUNCEME, Alerta Rio) para uso comercial, caso os conectores atuais dependam de endpoints não documentados ou de extração de páginas.
3. **Cotar as licenças comerciais:** Open-Meteo e OpenWeather.
4. **Abrir as changes no OpenSpec**, uma por capability nova:
   - `weather-ingestion` (conectores e modelo canônico)
   - `data-quality`
   - `station-registry`
   - `climate-query-api`
   - `weather-alerts`
   - `notifications`
   - change MODIFIED em `climate-data` e `crop-simulation`, para consumir a `climate-query-api`
5. **Prova de conceito da fase 1:** Open-Meteo + NASA POWER na `climate-api`, comparando a produtividade simulada com a configuração atual nas 21 regiões.

---

## 9. Referências consultadas

- Open-Meteo: <https://open-meteo.com/> (APIs de previsão, histórico e termos de uso)
- OpenWeather: <https://openweathermap.org/api> e Agro API <https://agromonitoring.com/>
- NASA POWER: <https://power.larc.nasa.gov/>
- ANA — manuais de sistemas e serviços de dados hidrológicos: <https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais-de-sistemas-e-servicos-de-disponibilizacao-de-dados-hidrologicos>
- ANA — serviço legado de telemetria: <https://telemetriaws1.ana.gov.br/ServiceANA.asmx>
- ANA — manual SRDH: <https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual_srdh_publica.pdf>
- CEMADEN — rede observacional: <https://www.gov.br/cemaden/pt-br/rede-observacional>
- CEMADEN — acesso via PED (documentação não oficial): <https://plataforma-clima-ambiente-readthedocs.readthedocs.io/en/latest/cemaden_data.html>
- INMET — estações automáticas: <https://portal.inmet.gov.br/servicos/esta%C3%A7%C3%B5es-autom%C3%A1ticas>
- INMET — como acessar os dados: <https://portal.inmet.gov.br/noticias/saiba-como-acessar-os-dados-meteorol%C3%B3gicos-dispon%C3%ADveis-no-site-do-inmet>
- SIBH (artigo XXVI SBRH sobre a arquitetura): <https://files.abrhidro.org.br/Eventos/Trabalhos/248/XXVI-SBRH0770-1-0-20250804-155205.pdf>
- FUNCEME — rede pluviométrica: <https://diariodonordeste.verdesmares.com.br/ceara/com-o-maior-sistema-do-nordeste-entenda-como-acontece-a-medicao-do-volume-de-chuva-no-ceara-1.3247866>
- Alerta Rio — relatório anual de chuva 2025: <https://www.sistema-alerta-rio.com.br/wp-content/uploads/2016/07/RELATORIO_ANUAL_CHUVA_2025.pdf>
- Alerta Rio — estações (ArcGIS REST, Geo-Rio): <https://pgeo3.rio.rj.gov.br/arcgis/rest/services/Geotecnia/Estacoes_AlertaRio/MapServer>
- Parceria INMET e Alerta Rio: <https://portal.inmet.gov.br/noticias/inmet-e-alerta-rio-são-parceiros-na-composição-dos-avisos-meteorológicos-para-o-rio-de-janeiro-rj>
