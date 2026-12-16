# Tasks

## 1. Projeção e base comum

- [x] 1.1 [backend] Migração `0004` do projector (`down_revision = "0003"`) só com os índices `estacao (lat, lon)` e `estacao (uf)`, sem mudar os handlers do projector; verificar com `EXPLAIN` que a série por estação e o LATERAL da última observação usam índice (D6)
- [x] 1.2 [backend] `explant_shared/geo.py`: fragmento SQL de caixa + haversine (distância em km, parâmetros nomeados) (D1); verificar com teste unitário da distância entre dois pontos conhecidos e da caixa de um raio

## 2. Rotas do gateway

- [x] 2.1 [backend] `GET /api/sources` (linhas de `leitura.fonte_saude`) e `GET /api/stations` (paginação e `ultima_hora` por LATERAL), com validação dentro da rota e `_erro(400, ...)` (D5), sem `HTTPException` para erros com mensagem própria; verificar com testes dos cenários "Fonte sem credencial" e "Fonte desabilitada" (linha inserida em `leitura.fonte_saude` com o papel do projector como fixture), "Filtro por UF" e "Limite inválido"
- [x] 2.2 [backend] `GET /api/stations/nearest` usando `explant_shared/geo.py`; verificar com testes dos cenários "Ponto no Rio de Janeiro", "Nenhuma estação no raio" e "Coordenada inválida"
- [x] 2.3 [backend] `GET /api/observations` (com `qualidade` e `completa`, 404 por `_erro` conforme D7) e `GET /api/observations/latest` (LATERAL, filtros por AND, corte em 500), com `SET LOCAL statement_timeout = '2s'` e 503 ao estourar (D8); verificar com testes dos cenários "Série de um dia", "Intervalo longo demais", "Estação inexistente", "Estação só com observações", "Últimas do RJ" e "Últimas sem filtro"
- [x] 2.4 [backend] `atualizado_em` = `max(atualizado_em)` de `leitura.fonte_saude` em todas as respostas (D4); OpenAPI em `/api/docs` e `/api/openapi.json` só com `EXPLANT_API_DOCS=true` (D9), com a variável no `.env.example` e no compose do gateway; verificar com o teste do cenário "Projeção parada" e com `/api/docs` respondendo 404 quando a variável é false

## 3. Verificação e documentação

- [ ] 3.1 [testes] Teste de desempenho com 12 meses de dados sintéticos (script de carga inserindo em `leitura` com o papel admin, fonte com prefixo `teste`, apagada no fim): cenário "Medição local" com p95 ≤ 300 ms, medido direto no gateway pela rede do compose (sem nginx, para não cair no limite de 60/min da borda); registrar o resultado no fim deste arquivo
- [x] 3.2 [docs] README: tabela das rotas de clima com exemplos de curl pela borda e a variável `EXPLANT_API_DOCS`; verificar executando os exemplos. A linha `weather-query` do mapa do CLAUDE.md e do `config.yaml` já existe; ajustar no retro (4.1), se preciso

## 4. Atualizar micro skills

- [x] 4.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Resultado da verificação 1.1

2026-12-16: `projector.alembic_version` = `0004`; índices `estacao_lat_lon_idx (lat, lon)` e `estacao_uf_idx (uf)` criados. `EXPLAIN` (com `enable_seqscan = off`, tabela de 33 estações): caixa → `Index Scan using estacao_lat_lon_idx`; filtro por UF → `Index Scan using estacao_uf_idx`; LATERAL da última observação → `Index Scan Backward using observacao_horaria_pkey` por estação.

## Lacunas de contexto
- Formatos de resposta escolhidos na implementação (a spec não fixa): `{itens, atualizado_em}` para fontes, próximas e últimas; `{total, itens, atualizado_em}` para estações; `{fonte, estacao, itens, atualizado_em}` para a série.
- O timeout de 2 s é testado só pelo mapeamento do SQLSTATE 57014 → 503; nenhuma consulta lenta real foi forçada.
- Armadilhas: com asyncpg, `exec_driver_sql` não aceita `%s` (use `text()` com parâmetros nomeados); `+` do fuso sem codificar na query chega como espaço (aceito pela rota).
- 3.2: o 503 (timeout de 2 s) não foi exercitado pela borda; o exemplo de `/api/observations` no README usa um intervalo que pode vir vazio.
