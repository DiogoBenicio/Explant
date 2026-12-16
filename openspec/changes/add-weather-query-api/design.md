# Design

## Context

Ver proposal.md — Why. O gateway lê o schema `leitura` com o papel `explant_gateway`, somente leitura (D7 de `add-async-backbone`). As tabelas `leitura.estacao` (PK `fonte, codigo`), `leitura.observacao_horaria` (PK `fonte, codigo, hora_utc`, mais o índice `observacao_horaria_hora_idx (hora_utc)`) e `leitura.fonte_saude` (PK `fonte`) vêm da migração `0003` da change 2 (D8 de `add-weather-ingestion-alerta-rio`). Elas não têm FK entre si, porque a ordem dos eventos não é garantida. O projector grava `fonte_saude.atualizado_em = now()` a cada upsert aceito.

Hoje o gateway (`app/main.py`) converte `RequestValidationError` em 422 "Requisição inválida". O handler de `HTTPException` descarta o `detail` e usa uma mensagem fixa por status. O OpenAPI está desligado (`docs_url=None`, `openapi_url=None`).

## Goals / Non-Goals

**Goals:** rotas estáveis, consultas indexadas e respostas previsíveis, sem tocar nos handlers do projector.

**Non-Goals:** cache HTTP e CDN; GraphQL; retenção da projeção.

## Decisions

1. **Busca por proximidade sem PostGIS**: pré-filtro por caixa delimitadora em `lat`/`lon` (índice btree `estacao (lat, lon)`) e ordenação por haversine em SQL. O fragmento SQL (caixa + distância em km, com parâmetros nomeados) fica em `explant_shared/geo.py`, para a change 5 reutilizar. Para dezenas de milhares de estações, isso fica bem abaixo de 300 ms. Alternativa descartada: trocar a imagem do Postgres por PostGIS, uma dependência pesada para um único caso de uso. Se aparecer consulta por polígono (talhões), reavaliar.
2. **Paginação por `limit`/`offset`** em estações: o conjunto é pequeno e estável. A série de observações não pagina, porque é limitada pelos 31 dias (até 744 linhas).
3. **Unidades no nome do campo** (`chuva_mm`, `temperatura_c`, ...), iguais ao modelo canônico, sem conversão no gateway. Cada hora traz também `qualidade` e `completa`.
4. **`atualizado_em` = `max(atualizado_em)` de `leitura.fonte_saude`**: uma linha por fonte, regravada pelo projector com `now()` a cada execução de coleta projetada. Não varre a tabela grande nem exige estado novo no projector. Fica nulo se nenhuma fonte publicou saúde ainda. Alternativa descartada: uma tabela de controle `projecao_estado` mantida pelo projector, que exigiria mudar os handlers dele.
5. **Validação dentro da rota**: os parâmetros de query são validados por um modelo pydantic chamado explicitamente na rota, e o primeiro erro vira `_erro(400, <mensagem pt-BR>)`. O 404 de estação usa `_erro(404, ...)` direto, nunca `HTTPException`, cujo handler troca a mensagem por "Rota não encontrada". O handler global de 422 não muda (fica fora do escopo de `api-gateway`).
6. **Última observação por `JOIN LATERAL`**: as estações são filtradas, ordenadas e cortadas em 500 numa CTE, e só depois o LATERAL busca a observação (o custo fica limitado a 500 estações, como em `/api/stations`). Para cada uma delas, `SELECT ... FROM leitura.observacao_horaria o WHERE o.fonte = e.fonte AND o.codigo = e.codigo ORDER BY o.hora_utc DESC LIMIT 1`, usando a PK `(fonte, codigo, hora_utc)`. O mesmo LATERAL dá o `ultima_hora` de `/api/stations`. A série por estação e intervalo também é coberta pela PK. Migração `0004` do projector (`down_revision = "0003"`) só com os índices `estacao (lat, lon)` e `estacao (uf)`. Alternativas descartadas: visão materializada atualizada a cada lote (o `REFRESH` roda dentro da transação da inbox e, sem `CONCURRENTLY`, bloqueia as leituras); tabela `ultima_observacao` com upsert no projector (rápida, mas acopla o projector; fica como plano B se o p95 de `/latest` falhar).
7. **Filtros e bordas**: filtros combinam por AND. Sem filtro, `/latest` ordena por `fonte, codigo` e corta em 500. O 404 de estação só vale se a chave não existir em `leitura.estacao` nem tiver observações.
8. **Limite de tempo por consulta**: `SET LOCAL statement_timeout = '2s'` na transação das rotas de clima. Se estourar, a resposta é 503 `{"error": "Serviço indisponível"}`, e o detalhe fica só no log.
9. **OpenAPI opcional**: `/api/docs` e `/api/openapi.json`, os dois sob `/api/` para a borda encaminhar, habilitados só com `EXPLANT_API_DOCS=true` (padrão false, mesmo padrão de `EXPLANT_TESTE_SSE`). O Swagger UI busca assets num CDN externo.

## Risks / Trade-offs

- [`offset` alto fica lento] → limite de 500 por página; com o volume previsto não é problema.
- [Consultas abertas a qualquer IP] → limite da borda (60/min por IP, rajada de 20); nenhuma rota escreve.
- [Consulta lenta (raio de 200 km, `/latest` sem filtro) segura uma conexão do pool] → `statement_timeout` de 2 s (D8).
- [LATERAL em `/latest` passa de 300 ms com muitas estações] → teto de 500 estações; plano B é a tabela `ultima_observacao` (D6).
- [O corte de 500 vale para estações, antes do LATERAL: estação sem observação ocupa uma vaga e não aparece, então `/latest` pode devolver menos de 500 itens mesmo havendo mais estações com observação adiante] → aceito; o cliente estreita com `fonte`, `uf` ou raio. Plano B (`ultima_observacao`) resolveria também isso (D6).
- [`atualizado_em` reflete a última saúde projetada, não a última observação] → toda coleta termina publicando saúde, então a diferença é de no máximo uma execução.
- [`leitura.observacao_horaria` não tem retenção, ao contrário do weather-db (730 dias), e o volume cresce sem limite e pesa no p95] → **decisão adiada**: fora de escopo desta change; reavaliar quando a base passar de 12 meses ou quando o teste de desempenho (3.1) se aproximar de 300 ms.
- [Docs expõem o esquema das rotas] → desligado por padrão (D9).
