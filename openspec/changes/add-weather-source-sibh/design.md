# Design

## Context

Ver proposal.md — Why. A referência é `SibhAdapter.js` da stratolit: `https://apps.spaguas.sp.gov.br/sibh/api/v2`, rotas `measurements/now` (catálogo e últimas 24 h) e `measurements` (série), com no máximo 10 `station_prefix_ids` por chamada.

## Goals / Non-Goals

**Goals:** coleta sem duplicar outras redes; quebra de contrato visível.

**Non-Goals:** piezômetros.

## Decisions

1. **Catálogo** a partir de `measurements/now?station_type_id=<pluvio>&hours=24&show_all=true&serializer=complete&public=true`. O dono vem do próprio registro, e a lista de donos ignorados é aplicada antes do upsert de estação.
2. **Série** em lotes de 10 prefixos por chamada, a 1 req/s.
3. **Validação de contrato** com modelos pydantic estritos por resposta: um erro de validação descarta a resposta inteira. Essa validação fica no núcleo (`ContratoQuebrado`) e é reutilizada pela FUNCEME.
4. **Equivalência** com a regra da change INMET quando ela já estiver arquivada; caso contrário, só a lista de donos ignorados.

## Risks / Trade-offs

- [API muda sem aviso] → validação estrita, saúde `falha` com motivo "contrato" e teste com fixture real.
- [Lista de donos incompleta gera duplicata] → `SIBH_SKIP_OWNERS` configurável e equivalência por distância.
