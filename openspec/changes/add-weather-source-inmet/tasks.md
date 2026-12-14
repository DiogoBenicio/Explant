# Tasks

## 1. Investigação

- [ ] 1.1 [backend] Confirmar com o `INMET_TOKEN` real o formato do catálogo e dos dados e localizar o endpoint da parceria INMET/Alerta Rio; registrar o resultado (URLs, formato, acesso) na seção Lacunas de contexto e, se houver endpoint, preencher `INMET_ALERTARIO_URL` no `.env.example` como comentário de exemplo

## 2. Fontes

- [ ] 2.1 [backend] Adaptador INMET com mapeamento de unidades e máscara do token em logs; verificar com testes dos cenários "Hora completa do INMET" e "Valor ausente do INMET"
- [ ] 2.2 [backend] Regra de equivalência entre fontes (haversine ≤ 200 m + nome normalizado) e campo `equivalente_a` no `weather.station.discovered`; verificar com testes dos cenários "Mesma estação em duas fontes" e "Estações vizinhas diferentes"
- [ ] 2.3 [backend] Fonte `inmet-alertario` (se 1.1 encontrou endpoint) ou só a desabilitação com saúde `desabilitada`; verificar com o teste do cenário "Parceria desabilitada"

## 3. Verificação e documentação

- [ ] 3.1 [testes] Verificação integrada com token real por 2 h: horas do INMET projetadas com radiação em MJ/m², zero 429 e token ausente dos logs; registrar o resultado no fim deste arquivo
- [ ] 3.2 [docs] README: linhas INMET e parceria na tabela de fontes, com como solicitar o token; verificar contra o `.env.example`

## 4. Atualizar micro skills

- [ ] 4.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
