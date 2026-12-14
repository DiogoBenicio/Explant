# Tasks

## 1. Fonte CEMADEN

- [ ] 1.1 [backend] Gestão do token (memória, margem de 120 s, lock, renovação única em 401/403) e filtro de log que mascara segredos; verificar com testes dos cenários "Token reutilizado", "Token recusado" e "Senha errada"
- [ ] 1.2 [backend] Adaptador CEMADEN (PED, rede 11, por UF), portando a lógica de `CemadenAdapter.js`/`cemadenTransformer.js` da stratolit, com fixture; verificar com testes dos cenários "Seis leituras na hora" e "UF fora da configuração"
- [ ] 1.3 [testes] Verificação integrada com a credencial real do `.env` por 2 h: chuva horária projetada e `grep` nos logs sem e-mail, senha ou token; sem credencial, saúde `sem_credencial`; registrar o resultado no fim deste arquivo
- [ ] 1.4 [docs] README: linha do CEMADEN na tabela de fontes, com o link de cadastro da PED e as variáveis a preencher; verificar contra o `.env.example`

## 2. Atualizar micro skills

- [ ] 2.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
