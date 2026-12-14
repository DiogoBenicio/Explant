# Design

## Context

Ver proposal.md — Why. O gateway lê o schema `leitura` com o papel `explant_gateway`, somente leitura (D7 de `add-async-backbone`). As tabelas `leitura.estacao`, `observacao_horaria` e `fonte_saude` vêm da change 2 (D8 de `add-weather-ingestion-alerta-rio`).

## Goals / Non-Goals

**Goals:** rotas estáveis e documentadas (OpenAPI) e consultas indexadas.

**Non-Goals:** cache HTTP e CDN; GraphQL.

## Decisions

1. **Busca por proximidade sem PostGIS**: pré-filtro por caixa delimitadora em `lat`/`lon` (índice btree composto) e ordenação por haversine em SQL. Para dezenas de milhares de estações isso fica bem abaixo de 300 ms. Alternativa descartada: trocar a imagem do Postgres por PostGIS, uma dependência pesada para um único caso de uso. Se aparecer consulta por polígono (talhões), reavaliar.
2. **Paginação por `limit`/`offset`** em estações: o conjunto é pequeno e estável. A série de observações não pagina, porque é limitada pelos 31 dias (até 744 linhas).
3. **Unidades no nome do campo** (`chuva_mm`, `temperatura_c`, ...), iguais ao modelo canônico, sem conversão no gateway.
4. **`atualizado_em`** vem de `max(occurred_at)` da tabela `fonte_saude`/`observacao_horaria`, mantido pelo projector numa linha de controle `leitura.projecao_estado`, para não varrer a tabela grande.
5. **Validação com pydantic** (parâmetros de query) e mensagens 400 em pt-BR, no formato de erro do gateway.
6. **Índices novos** (migração do projector): `observacao_horaria (fonte, codigo, hora_utc DESC)`, já existente desde a change 2; `estacao (lat, lon)`; `estacao (uf)`; e a visão `ultima_observacao` (`DISTINCT ON (fonte, codigo)`), materializada e atualizada pelo projector a cada lote.

## Risks / Trade-offs

- [Visão materializada atrasada em relação às observações] → é atualizada a cada lote; o atraso fica coberto por `atualizado_em`.
- [`offset` alto fica lento] → limite de 500 por página; com o volume previsto não é problema.
- [Consultas abertas a qualquer IP] → limite da borda; nenhuma rota escreve.
