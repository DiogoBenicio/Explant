#!/usr/bin/env bash
# Verifica a integridade do sistema de agentes e micro skills (design D7 da change agent-skill-system).
# Uso: .claude/scripts/check-agent-system.sh   → código 0 se tudo passar; lista as violações caso contrário.
# Este script é a fonte única dos limites (linhas, palavras) citados no CLAUDE.md e nas lentes.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SKILLS="$ROOT/.claude/skills"
AGENTS="$ROOT/.claude/agents"
GUIDE="$ROOT/CLAUDE.md"
SPECS="$ROOT/openspec/specs"
CONFIG="$ROOT/openspec/config.yaml"

LIMIT_KB=40; LIMIT_BMAD=80; LIMIT_AGENT=30; LIMIT_GUIDE=120; LIMIT_DESC_WORDS=25
# Termos que denunciam fato do projeto dentro de uma lente (case-insensitive).
FORBIDDEN_IN_LENS='proj-lambda|explant|lambda_function|app\.js|farm\.js|nasa|aquacrop|lambda|localstorage|chart\.js|fazendinha|hargreaves|us-east-1|maize|8001|pt-br|strapi|prefeitura|prest\.cs|jest'
READ_ONLY_AGENTS='scout runner reviewer analyst git-ops'
VALID_MODELS='haiku sonnet opus inherit'
VALID_EFFORTS='low medium high xhigh max'

fails=0
fail() { echo "FALHA [$1] $2"; fails=$((fails + 1)); }

# Número de linhas depois do frontmatter (entre o primeiro par de '---').
body_lines() { awk 'NR==1 && $0=="---"{fm=1; next} fm && $0=="---"{fm=0; next} !fm{n++} END{print n+0}' "$1"; }
# Valor de um campo simples do frontmatter.
fm_field() { awk -v k="$2" 'NR==1 && $0=="---"{fm=1; next} fm && $0=="---"{exit} fm && index($0, k":")==1 {sub("^"k":[ ]*",""); print; exit}' "$1"; }
# Itens de 'skills:' do frontmatter, em lista com '-' ou inline ([a, b]).
fm_skills() {
  awk 'NR==1 && $0=="---"{fm=1; next} fm && $0=="---"{exit}
       fm && /^skills:/{ line=$0; sub(/^skills:[ ]*/,"",line); if (line != "") { gsub(/[][,]/," ",line); n=split(line,a," "); for(i=1;i<=n;i++) print a[i] } s=1; next }
       fm && s && /^[ ]+- /{sub(/^[ ]+- /,""); print; next}
       fm && s && !/^[ ]/{s=0}' "$1"
}
words() { echo "$1" | wc -w; }

[ -f "$GUIDE" ] || { echo "FALHA [0] CLAUDE.md não encontrado"; exit 1; }

# Catálogo: nomes entre crases nas linhas de camada da seção "Catálogo de skills".
catalog_section=$(awk '/^## Catálogo de skills/{c=1; next} c && /^## /{c=0} c && /^- \*\*/' "$GUIDE")
catalog=$(printf '%s\n' "$catalog_section" | grep -oE '`(openspec|bmad-|kb-)[a-z0-9-]*`' | tr -d '`' | sort)
dirs=$(find "$SKILLS" -mindepth 1 -maxdepth 1 \( -type d -o -type l \) -printf '%f\n' 2>/dev/null | sort)

# 1. Catálogo ↔ pastas, sem repetição, cada nome na linha da sua camada.
dups=$(printf '%s\n' "$catalog" | uniq -d)
[ -n "$dups" ] && fail 1 "skills repetidas no catálogo: $(echo $dups)"
for d in $dirs; do printf '%s\n' "$catalog" | grep -qx "$d" || fail 1 "skill '$d' existe mas não está no catálogo do CLAUDE.md"; done
for c in $(printf '%s\n' "$catalog" | sort -u); do [ -f "$SKILLS/$c/SKILL.md" ] || fail 1 "skill '$c' está no catálogo mas não existe ($SKILLS/$c/SKILL.md)"; done
check_layer() { # $1 = rótulo da linha, $2 = regex de prefixo permitido
  local names; names=$(printf '%s\n' "$catalog_section" | grep -E "^- \*\*$1" | grep -oE '`[a-z0-9-]+`' | tr -d '`')
  [ -n "$names" ] || fail 1 "linha de camada '$1' ausente no catálogo"
  for n in $names; do echo "$n" | grep -qE "$2" || fail 1 "'$n' está na camada '$1' mas não tem o prefixo dela"; done
}
check_layer "Fluxo" '^openspec(-|$)'; check_layer "Lentes" '^bmad-'; check_layer "Conhecimento" '^kb-'

# 2. Prefixo por camada, name = pasta, descrições únicas e curtas.
descs=""
for d in $dirs; do
  case "$d" in openspec|openspec-*|bmad-*|kb-*) ;; *) fail 2 "skill '$d' sem prefixo de camada válido";; esac
  f="$SKILLS/$d/SKILL.md"; [ -f "$f" ] || continue
  [ "$(fm_field "$f" name)" = "$d" ] || fail 2 "skill '$d': campo name diferente da pasta"
  desc=$(fm_field "$f" description); [ -n "$desc" ] || fail 2 "skill '$d' sem description"
  case "$d" in bmad-*|kb-*) w=$(words "$desc"); [ "$w" -le $LIMIT_DESC_WORDS ] || fail 2 "skill '$d': description com $w palavras (máx. $LIMIT_DESC_WORDS)";; esac
  descs+="$desc"$'\n'
done
ddup=$(printf '%s' "$descs" | sort | uniq -d | grep -v '^$')
[ -n "$ddup" ] && fail 2 "descrições duplicadas: $ddup"

# 3. Limites de tamanho e linha 'Fontes:' nas kb.
for d in $dirs; do
  f="$SKILLS/$d/SKILL.md"; [ -f "$f" ] || continue
  n=$(body_lines "$f")
  case "$d" in
    kb-*)   [ "$n" -le $LIMIT_KB ]   || fail 3 "$d: corpo com $n linhas (máx. $LIMIT_KB)"
            grep -q '^Fontes:' "$f" || fail 3 "$d: sem linha 'Fontes:'";;
    bmad-*) [ "$n" -le $LIMIT_BMAD ] || fail 3 "$d: corpo com $n linhas (máx. $LIMIT_BMAD)";;
  esac
done
g=$(wc -l < "$GUIDE"); [ "$g" -le $LIMIT_GUIDE ] || fail 3 "CLAUDE.md com $g linhas (máx. $LIMIT_GUIDE)"

# 4. Mapa ↔ capabilities (nos dois sentidos, e com o config.yaml); toda skill citada existe.
if [ -d "$SPECS" ]; then
  caps=$(find "$SPECS" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort)
  for cap in $caps; do
    grep -qE "^\| $cap \|" "$GUIDE" || fail 4 "capability '$cap' sem linha no mapa do CLAUDE.md"
    [ -f "$CONFIG" ] && { grep -qE "^  - $cap:" "$CONFIG" || fail 4 "capability '$cap' ausente do mapa de capabilities do config.yaml"; }
  done
  map_rows=$(awk '/^### Capability → kb/{c=1; next} c && /^#/{c=0} c' "$GUIDE" | grep -oE '^\| [a-z0-9-]+ \|' | tr -d '| ')
  # Capability de change ativa (openspec/changes/<nome>/specs/<cap>) pode entrar no mapa antes do archive.
  change_caps=$(find "$ROOT/openspec/changes" -mindepth 3 -maxdepth 3 -type d -path '*/specs/*' -not -path '*/archive/*' -printf '%f\n' 2>/dev/null | sort -u)
  for r in $map_rows; do printf '%s\n%s\n' "$caps" "$change_caps" | grep -qx "$r" || fail 4 "linha do mapa '$r' sem capability em openspec/specs/ nem em change ativa"; done
else
  fail 4 "openspec/specs/ não encontrado"
fi
refs=$( { cat "$GUIDE" "$AGENTS"/*.md "$SKILLS"/bmad-*/SKILL.md "$SKILLS"/kb-*/SKILL.md 2>/dev/null | grep -oE '`(bmad|kb)-[a-z0-9-]+`' | tr -d '`';
          [ -f "$CONFIG" ] && grep -oE '\b(bmad|kb)-[a-z0-9]+(-[a-z0-9]+)*' "$CONFIG"; } | sort -u)
for r in $refs; do [ -d "$SKILLS/$r" ] || fail 4 "referência a skill inexistente: '$r'"; done
[ -f "$CONFIG" ] && { grep -q 'Atualizar micro skills' "$CONFIG" || fail 4 "config.yaml sem a rule do grupo final 'Atualizar micro skills'"; }

# 5. Agentes: tamanho, modelo, esforço, ferramentas, skills pré-carregadas, tabela do CLAUDE.md nos dois sentidos.
agent_files=$(find "$AGENTS" -maxdepth 1 -name '*.md' 2>/dev/null | sort)
[ -n "$agent_files" ] || fail 5 "nenhum agente em .claude/agents/"
table=$(awk '/^## Agentes/{c=1; next} c && /^## /{c=0} c' "$GUIDE")
table_agents=$(printf '%s\n' "$table" | grep -oE '^\| `[a-z-]+`' | tr -d '|` ')
pkg_hashes=""
for a in $agent_files; do
  an=$(basename "$a" .md)
  [ "$(fm_field "$a" name)" = "$an" ] || fail 5 "agente '$an': campo name diferente do arquivo"
  n=$(wc -l < "$a"); [ "$n" -le $LIMIT_AGENT ] || fail 3 "agente '$an' com $n linhas (máx. $LIMIT_AGENT)"
  w=$(words "$(fm_field "$a" description)"); [ "$w" -le $LIMIT_DESC_WORDS ] || fail 2 "agente '$an': description com $w palavras (máx. $LIMIT_DESC_WORDS)"
  tools=$(fm_field "$a" tools)
  echo "$tools" | grep -qw Skill || fail 5 "agente '$an' sem a ferramenta Skill"
  case " $READ_ONLY_AGENTS " in *" $an "*) echo "$tools" | grep -qwE 'Edit|Write' && fail 5 "agente somente leitura '$an' tem Edit/Write";; esac
  model=$(fm_field "$a" model)
  case " $VALID_MODELS " in *" $model "*) ;; *) fail 5 "agente '$an': model '$model' inválido";; esac
  tmodel=$(printf '%s\n' "$table" | grep -E "^\| \`$an\` \|" | awk -F'|' '{gsub(/ /,"",$3); print $3}')
  printf '%s\n' "$table_agents" | grep -qx "$an" || fail 5 "agente '$an' existe mas não está na tabela do CLAUDE.md"
  [ -n "$tmodel" ] && [ "$tmodel" != "$model" ] && fail 5 "agente '$an': model '$model' diferente do CLAUDE.md ('$tmodel')"
  effort=$(fm_field "$a" effort)
  case " $VALID_EFFORTS " in *" $effort "*) ;; *) fail 5 "agente '$an': effort '$effort' ausente ou inválido";; esac
  teffort=$(printf '%s\n' "$table" | grep -E "^\| \`$an\` \|" | awk -F'|' '{gsub(/ /,"",$4); print $4}')
  [ -n "$teffort" ] && [ "$teffort" != "$effort" ] && fail 5 "agente '$an': effort '$effort' diferente do CLAUDE.md ('$teffort')"
  for s in $(fm_skills "$a"); do
    case "$s" in kb-*) fail 5 "agente '$an' pré-carrega '$s' (kb-* chega só pelo pacote de contexto)";; esac
    [ -d "$SKILLS/$s" ] || fail 5 "agente '$an' pré-carrega skill inexistente '$s'"
  done
  blk=$(awk '/^## Pacote de contexto/{c=1; next} c && /^## /{c=0} c' "$a")
  [ -n "$blk" ] && pkg_hashes+="$(printf '%s' "$blk" | md5sum | cut -c1-8) $an"$'\n'
done
for a in $table_agents; do [ -f "$AGENTS/$a.md" ] || fail 5 "agente '$a' está no CLAUDE.md mas não existe"; done
variants=$(printf '%s' "$pkg_hashes" | awk 'NF{print $1}' | sort -u | wc -l)
[ "$variants" -le 1 ] || fail 5 "bloco 'Pacote de contexto' divergente entre agentes: $(printf '%s' "$pkg_hashes" | tr '\n' ' ')"

# 6. Lentes sem fatos do projeto.
for f in "$SKILLS"/bmad-*/SKILL.md; do
  [ -f "$f" ] || continue
  hits=$(grep -niE "$FORBIDDEN_IN_LENS" "$f" | head -3)
  [ -n "$hits" ] && fail 6 "$(basename "$(dirname "$f")") cita fato do projeto: $(echo "$hits" | tr '\n' ' ')"
done

# 7. Layout do OpenSpec: .agents/skills/ é o depósito interno do CLI e só guarda skills openspec*;
#    em .claude/ o único link permitido é skill openspec* apontando para lá, e nenhum link quebrado.
if [ -e "$ROOT/.agents" ] || [ -L "$ROOT/.agents" ]; then
  extra=$(find "$ROOT/.agents" -mindepth 1 -maxdepth 1 ! -name skills -printf '%f ' 2>/dev/null)
  [ -n "$extra" ] && fail 7 ".agents/ contém algo além de skills/: $extra"
  for d in $(find "$ROOT/.agents/skills" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null); do
    case "$d" in openspec|openspec-*) ;; *) fail 7 ".agents/skills/$d não é skill do OpenSpec (skills do projeto ficam em .claude/skills/)";; esac
  done
fi
for l in $(find "$ROOT/.claude" -type l); do
  n=$(basename "$l"); t=$(readlink "$l")
  case "$n" in openspec|openspec-*) ;; *) fail 7 "link simbólico não permitido: $l";; esac
  case "$t" in *.agents/skills/"$n") ;; *) fail 7 "link $l aponta para '$t' (esperado .agents/skills/$n)";; esac
  [ -e "$l" ] || fail 7 "link quebrado: $l"
done

if [ "$fails" -eq 0 ]; then echo "OK: sistema de agentes íntegro ($(echo "$dirs" | wc -w) skills, $(echo "$agent_files" | wc -w) agentes)"; exit 0; fi
echo "$fails falha(s)"; exit 1
