# Tasks

## 1. Fonte ANA

- [ ] 1.1 [backend] Adaptador ANA (catálogo + dados, XML com `defusedxml`), portando a lógica de `AnaAdapter.js`/`anaTransformer.js` da stratolit, com fixtures XML; verificar com testes dos cenários "Estação com chuva e nível" e "Resposta sem dados"
- [ ] 1.2 [backend] Cursor com orçamento, pulo de estações paradas e catálogo de reserva; verificar com testes dos cenários "Orçamento esgotado", "Estação desativada de fato" e "Catálogo indisponível"
- [ ] 1.3 [testes] Verificação integrada: compose com `ANA_ENABLED=true` por 3 h; conferir estações da ANA no `explant-database`, zero 429 e nenhuma execução acima de 540 s; registrar o resultado no fim deste arquivo
- [ ] 1.4 [docs] README: linha da ANA na tabela de fontes (acesso, cadência, variáveis); verificar a tabela contra o `.env.example`

## 2. Atualizar micro skills

- [ ] 2.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
