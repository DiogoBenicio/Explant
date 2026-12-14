# Tasks

## 1. Projeção

- [ ] 1.1 [backend] Migração do projector: índices `estacao (lat, lon)` e `estacao (uf)`, visão materializada `ultima_observacao` atualizada a cada lote e `projecao_estado`; verificar com teste de integração que a visão reflete um lote novo

## 2. Rotas do gateway

- [ ] 2.1 [backend] `GET /api/sources` e `GET /api/stations` com validação e paginação; verificar com testes dos cenários "Fonte sem credencial", "Filtro por UF" e "Limite inválido"
- [ ] 2.2 [backend] `GET /api/stations/nearest` (caixa + haversine); verificar com testes dos cenários "Ponto no Rio de Janeiro", "Nenhuma estação no raio" e "Coordenada inválida"
- [ ] 2.3 [backend] `GET /api/observations` e `GET /api/observations/latest`; verificar com testes dos cenários "Série de um dia", "Intervalo longo demais", "Estação inexistente" e "Últimas do RJ"
- [ ] 2.4 [backend] `atualizado_em` em todas as respostas e OpenAPI em `/api/docs`; verificar com o teste do cenário "Projeção parada"

## 3. Verificação e documentação

- [ ] 3.1 [testes] Teste de desempenho com 12 meses de dados sintéticos (script de carga): cenário "Medição local" com p95 ≤ 300 ms; registrar o resultado no fim deste arquivo
- [ ] 3.2 [docs] README: tabela das rotas de clima com exemplos de curl pela borda; `config.yaml` e mapa do CLAUDE.md com `weather-query` → `kb-services`, `kb-weather-sources`; verificar executando os exemplos e com `.claude/scripts/check-agent-system.sh` com código 0

## 4. Atualizar micro skills

- [ ] 4.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
