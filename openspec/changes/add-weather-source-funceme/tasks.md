# Tasks

## 1. Fonte FUNCEME

- [ ] 1.1 [backend] Adaptador FUNCEME (descoberta por instituição, série horária, instituições ignoradas, contrato validado), portando a lógica de `FuncemeAdapter.js`/`funcemeTransformer.js` da stratolit, com fixtures; verificar com testes dos cenários "Estação de instituição ignorada" e "Estação própria"
- [ ] 1.2 [backend] Cursor com orçamento e catálogo de reserva de 7 dias (reutilizando o da ANA, se existir); verificar com o teste do cenário "Orçamento da FUNCEME esgotado"
- [ ] 1.3 [testes] Verificação integrada por 3 h: estações da FUNCEME projetadas e nenhuma execução acima de 540 s; registrar o resultado no fim deste arquivo
- [ ] 1.4 [docs] README: linha da FUNCEME na tabela de fontes, com a orientação de `FUNCEME_SKIP_INSTITUICOES=INMET` quando o INMET estiver ativo; verificar contra o `.env.example`

## 2. Atualizar micro skills

- [ ] 2.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
