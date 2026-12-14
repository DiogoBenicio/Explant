# Tasks

## 1. Fonte SIBH

- [ ] 1.1 [backend] Validação de contrato no núcleo (`ContratoQuebrado`, pydantic estrito) com saúde `falha`/"contrato"; verificar com o teste do cenário "Campo renomeado pela origem"
- [ ] 1.2 [backend] Adaptador SIBH (catálogo, lotes de 10, donos ignorados), portando a lógica de `SibhAdapter.js`/`sibhTransformer.js` da stratolit, com fixtures; verificar com testes dos cenários "Posto de dono ignorado" e "Posto próprio"
- [ ] 1.3 [testes] Verificação integrada por 2 h: postos do SIBH projetados e nenhuma estação de dono ignorado na fonte `sibh`; registrar o resultado no fim deste arquivo
- [ ] 1.4 [docs] README: linha do SIBH na tabela de fontes, com o aviso de API não documentada; verificar contra o `.env.example`

## 2. Atualizar micro skills

- [ ] 2.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
