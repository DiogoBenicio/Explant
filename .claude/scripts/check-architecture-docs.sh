#!/usr/bin/env bash
# Hook PreToolUse (Bash): docs de arquitetura em dia antes de commit/push em develop.
# - git commit em develop: lembrete (não bloqueia) se o stage mexe em arquitetura sem tocar nos docs.
# - git push de develop: bloqueia se os commits a enviar mexem em arquitetura sem tocar nos docs,
#   a menos que a verificação tenha sido registrada para o HEAD atual:
#     git rev-parse HEAD > "$(git rev-parse --git-dir)/explant-arch-docs-ok"
# Regra completa: .claude/skills/kb-deploy/SKILL.md (seção Repositório).
set -u
cmd=$(jq -r '.tool_input.command // ""')
dir="${CLAUDE_PROJECT_DIR:-$(pwd)}"
g() { git -C "$dir" "$@"; }

printf '%s' "$cmd" | grep -qE '(^|[;&|[:space:]])git[[:space:]]+(-[^[:space:]]+[[:space:]]+)*(commit|push)([[:space:]]|$)' || exit 0
branch=$(g rev-parse --abbrev-ref HEAD 2>/dev/null) || exit 0

ARCH='^(services/|proj-lambda/|explant-web/|docker-compose\.yml$|openspec/(specs|changes)/|openspec/roadmap\.md$)'
DOCS='^doc/architecture(\.md|-diagram\.html)$'
MSG="Verifique se doc/architecture.md (resumido, só texto, sem código) e doc/architecture-diagram.html (diagramas no array D e situação das changes em STEPS) refletem a mudança, seguindo a regra da kb-deploy (seção Repositório)."

check() { # lista de arquivos em stdin → 0 se mexe em arquitetura sem tocar nos docs
  local files; files=$(cat)
  printf '%s\n' "$files" | grep -qE "$ARCH" || return 1
  printf '%s\n' "$files" | grep -qE "$DOCS" && return 1
  return 0
}

if printf '%s' "$cmd" | grep -qE 'git[[:space:]]+(-[^[:space:]]+[[:space:]]+)*commit'; then
  [ "$branch" = develop ] || exit 0
  if g diff --cached --name-only | check; then
    jq -n --arg m "Commit em develop com mudança de arquitetura sem atualizar os docs. $MSG Se não precisar, siga em frente; o push vai pedir a confirmação." \
      '{hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:$m}}'
  fi
  exit 0
fi

# push
if printf '%s' "$cmd" | grep -qE '(^|[[:space:]:])develop([[:space:]]|$)'; then ref=develop
elif [ "$branch" = develop ]; then ref=HEAD
else exit 0; fi
head=$(g rev-parse "$ref" 2>/dev/null) || exit 0
ok="$(g rev-parse --absolute-git-dir)/explant-arch-docs-ok"
[ -f "$ok" ] && [ "$(cat "$ok")" = "$head" ] && exit 0

base=$(g rev-parse --verify -q origin/develop) || base=$(g hash-object -t tree /dev/null)
if g diff --name-only "$base" "$ref" | check; then
  jq -n --arg m "Push de develop bloqueado: os commits a enviar mexem em arquitetura sem atualizar os docs. $MSG Depois de atualizar e commitar, ou de confirmar que não precisa, registre a verificação: git rev-parse HEAD > \"\$(git rev-parse --git-dir)/explant-arch-docs-ok\" e repita o push." \
    '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$m}}'
fi
exit 0
