# Tasks

> **Dono de arquivo na Fase 1 (worktree).** Pré-requisito: `extend-weather-core-sources` mergeada em `develop`.
> - **Pode tocar:**
>   - `services/explant-weather-worker/app/fontes/inmet.py` e `inmet_alertario.py`;
>   - `app/persistencia.py` (só a equivalência; o INMET é o único dono nesta fase);
>   - `tests/test_inmet*.py`, `tests/test_equivalencia*.py` e `tests/fixtures/inmet*`;
>   - o bloco sob `# --- INMET` no `docker-compose.yml`;
>   - o bloco INMET do `.env.example` (só pela tarefa 1.1);
>   - esta pasta.
> - **Não toca:** `registro.py`, `agendador.py`, `http.py`, `fontes/base.py`, `tests/conftest.py`, `requirements.txt`, `explant-shared/` (contratos e logs), projector, `README.md`, `openspec/roadmap.md`, `.claude/`, `CLAUDE.md`.
> - Faltou algo no núcleo: pare e registre em Lacunas de contexto.
> - Não suba o compose no worktree (nomes e portas fixos).

## 1. Investigação (Fase 1)

- [ ] 1.1 [backend] Confirmar com o `INMET_TOKEN` real:
  - o formato do catálogo e dos dados;
  - a semântica de `HR_MEDICAO` (fim do intervalo);
  - se existe o endpoint em lote por hora (todas as estações numa chamada).

  Localizar o endpoint da parceria INMET/Alerta Rio. Registrar o resultado (URLs, formato, acesso e a opção escolhida, (a) lote ou (b) por estação) na seção Lacunas de contexto. Se for (b), acrescentar `INMET_ORCAMENTO_S=540` ao bloco INMET do `.env.example`. Se houver endpoint da parceria, preencher `INMET_ALERTARIO_URL` como comentário de exemplo.

## 2. Fontes (Fase 1)

- [x] 2.1 [backend] Adaptador INMET em `app/fontes/inmet.py` com `DEFINICAO` (`credenciais=("INMET_TOKEN",)`), mapeamento de unidades, radiação negativa → 0, `coletar_por_item` (e orçamento, se for a opção b); verificar com testes dos cenários "Hora completa do INMET", "Valor ausente do INMET", "Estação do INMET com erro" e "Token fora dos registros" (caplog, outbox e `coleta_execucao.erro`)
- [x] 2.2 [backend] Equivalência em `app/persistencia.py` (bbox + haversine ≤ 200 m + nome normalizado, sem encadear, em `metadados.equivalente_a`, log `estacao_equivalente`); verificar com testes dos cenários "Mesma estação em duas fontes", "Estações vizinhas diferentes" e "Sem encadeamento", e conferir que o payload continua válido em `PayloadEstacaoDescoberta` v1
- [ ] 2.3 [backend] Fonte `inmet-alertario` em `app/fontes/inmet_alertario.py` com `credenciais=("INMET_ALERTARIO_URL",)` (coleta só se 1.1 encontrou endpoint; senão só a definição); verificar com testes dos cenários "Parceria desabilitada" e "Parceria sem endpoint"
- [ ] 2.4 [backend] Compose: `INMET_ENABLED`, `INMET_TOKEN`, `INMET_CRON`, `INMET_RATE_POR_S`, `INMET_ALERTARIO_ENABLED` e `INMET_ALERTARIO_URL` (e `INMET_ORCAMENTO_S`, se for a opção b) sob `# --- INMET`; verificar com `docker compose config`

## 3. Integração (Fase 2, após o merge, na sessão principal)

- [ ] 3.1 [testes] Fase 2 (após o merge, na sessão principal): registrar aqui o resultado da verificação integrada única (~3 h, cinco fontes, `develop`) para o INMET: com token real, horas projetadas com radiação em MJ/m², zero 429 do host do INMET e token ausente dos logs; sem token, saúde `sem_credencial`
- [x] 3.2 [docs] Fase 2 (após o merge, na sessão principal): README, linhas INMET e parceria nas fontes, com como solicitar o token e o significado de `metadados.equivalente_a`; verificar contra o `.env.example`
- [x] 3.3 [docs] Fase 2 (após o merge, na sessão principal): `openspec/roadmap.md`, status da 4c

## 4. Atualizar micro skills

- [x] 4.1 [docs] Fase 2 (após o merge, na sessão principal): knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas (bloco curto do INMET e regra de equivalência na `kb-weather-sources`, mantendo ≤ 40 linhas); verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
- Fase 1, sem token: opção (b) por estação, com rodízio em `ctx.cursor["ultima"]`. Suposições para a 1.1: `/estacoes/T` público; `/token/estacao/{ini}/{fim}/{codigo}/{token}` com `HR_MEDICAO` HHMM UTC como fim do intervalo; `RAD_GLO` em kJ/m²; endpoint em lote não provado; ~600 estações a 1 req/s pedem `INMET_ORCAMENTO_S=540` (ciclo em 2 execuções); conferir se o INMET publica a hora a tempo do cron `15 * * * *`.
- Fase 1: token no caminho da URL vazava pelo logger `httpx` em INFO. Corrigido no núcleo (`app/http.py` põe `httpx`/`httpcore` em WARNING, com teste); o `_calar_httpx` do adaptador ficou redundante.
- Fase 1: bloco `# --- INMET` aplicado sem `INMET_ALERTARIO_ENABLED`/`INMET_ALERTARIO_URL` (entram com a 1.1 e a 2.3); 2.4 fica aberta até lá.
