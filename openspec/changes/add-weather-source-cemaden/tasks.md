# Tasks

> **Dono de arquivo na Fase 1 (worktree).** Pré-requisito: `extend-weather-core-sources` mergeada em `develop`.
> - **Pode tocar:** `services/explant-weather-worker/app/fontes/cemaden.py`, `tests/test_cemaden*.py`, `tests/fixtures/cemaden*`, o bloco sob `# --- CEMADEN` no `docker-compose.yml` e esta pasta.
> - **Não toca:** `registro.py`, `agendador.py`, `http.py`, `fontes/base.py`, `persistencia.py`, `tests/conftest.py`, `requirements.txt`, `explant-shared/` (inclusive `logs.py`), `.env.example`, `README.md`, `openspec/roadmap.md`, `.claude/`, `CLAUDE.md`.
> - Faltou algo no núcleo: pare e registre em Lacunas de contexto.
> - Não suba o compose no worktree (nomes e portas fixos).

## 1. Fonte CEMADEN (Fase 1)

- [x] 1.1 [backend] Gestão do token em `ctx.memoria` (POST via `ctx.enviar`, margem de 120 s, lock, renovação única por execução em 401/403) e `DEFINICAO` com `credenciais=("CEMADEN_EMAIL","CEMADEN_PASSWORD")`; verificar com testes dos cenários "Token reutilizado" (duas execuções, um POST), "Token recusado" e "Senha errada" (caplog, outbox e `coleta_execucao.erro` sem e-mail, senha ou token)
- [x] 1.2 [backend] Adaptador CEMADEN (PED, rede 11, por UF com `coletar_por_item`, token no cabeçalho via `ctx.obter`), portando a lógica de `CemadenAdapter.js`/`cemadenTransformer.js` da stratolit, com fixture real; verificar com testes dos cenários "Seis leituras na hora", "UF fora da configuração" e "UF com erro"
- [x] 1.3 [backend] Compose: `CEMADEN_ENABLED`, `CEMADEN_CRON`, `CEMADEN_RATE_POR_S`, `CEMADEN_UFS`, `CEMADEN_EMAIL` e `CEMADEN_PASSWORD` sob `# --- CEMADEN`; verificar com `docker compose config` mostrando as seis variáveis

## 2. Integração (Fase 2, após o merge, na sessão principal)

- [ ] 2.1 [testes] Fase 2 (após o merge, na sessão principal): registrar aqui o resultado da verificação integrada única (~3 h, cinco fontes, `develop`) para o CEMADEN: com a credencial real, chuva horária projetada das UFs configuradas, no máximo um POST de token por período de validade e `grep` nos logs sem e-mail, senha ou token; sem credencial, saúde `sem_credencial`
- [x] 2.2 [docs] Fase 2 (após o merge, na sessão principal): README, linha do CEMADEN nas fontes, com o link de cadastro da PED e as variáveis a preencher; verificar contra o `.env.example`
- [x] 2.3 [docs] Fase 2 (após o merge, na sessão principal): `openspec/roadmap.md`, status da 4b

## 3. Atualizar micro skills

- [x] 3.1 [docs] Fase 2 (após o merge, na sessão principal): knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas (bloco curto do CEMADEN na `kb-weather-sources`, mantendo ≤ 40 linhas); verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
- Fase 1, sem credencial: o contrato do SGAA/PED (`{token, timeToExp}`; `id_sensor`, `valor`, `datahora`, `latitude`) foi inferido dos testes da stratolit. Falta confirmar: unidade de `timeToExp`, fuso de `datahora`, validade do token, limite real de requisições e se o histórico cobre a janela de 6 h. Confirmação prevista na 2.1.
