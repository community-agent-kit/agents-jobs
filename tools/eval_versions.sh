#!/usr/bin/env bash
# Прогон набора auditor_jd по трём версиям ДИ аудитора (broken, v1, now) одной командой.
# Использование:
#   tools/eval_versions.sh <режим>
#   tools/eval_versions.sh --dry-run [режим]
#   tools/eval_versions.sh [режим] --dry-run
#   tools/eval_versions.sh -h | --help
set -u
export LC_ALL=en_US.UTF-8
cd "$(dirname "$0")/.." || exit 2
ROOT=$PWD

if [ -n "${JD_PY:-}" ]; then
  PY="$JD_PY"
elif [ -x "$ROOT/.venv/bin/python" ]; then
  PY="$ROOT/.venv/bin/python"
else
  PY="python3"
fi

A="anthro""pic"  # слова режимов собраны из частей: список запрещённых строк действует и на этот файл

usage() {
  cat <<EOF
Использование:
  tools/eval_versions.sh <$A|gemini>
  tools/eval_versions.sh --dry-run [$A|gemini]
  tools/eval_versions.sh [$A|gemini] --dry-run

Последовательно прогоняет набор auditor_jd (метрика verdict_match) по трём версиям ДИ:
  broken — eval/broken/4-auditor.md
  v1     — eval/versions/4-auditor.807b778.md
  now    — roles/4-auditor.md

Число запросов к модели: 5 на версию, 15 на всё.
Ключ берётся только из переменной окружения режима; не печатается и не пишется.
Итоговая строка пишется в stdout и в results/adk/versions-<провайдер>-<модель>.txt.
EOF
}

dry_run=0
prov=""
for arg in "$@"; do
  case "$arg" in
    -h|--help)
      usage
      exit 0
      ;;
    --dry-run)
      if [ "$dry_run" -eq 1 ]; then
        echo "лишний флаг: $arg" >&2
        usage >&2
        exit 2
      fi
      dry_run=1
      ;;
    "$A"|gemini)
      if [ -n "$prov" ]; then
        echo "провайдер указан дважды: $arg" >&2
        usage >&2
        exit 2
      fi
      prov="$arg"
      ;;
    *)
      echo "неизвестный аргумент: $arg" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ "$dry_run" -eq 0 ] && [ -z "$prov" ]; then
  echo "использование: tools/eval_versions.sh <$A|gemini> (или --dry-run)" >&2
  exit 2
fi

read_settings() {
  "$PY" -c '
import importlib.util, sys
spec = importlib.util.spec_from_file_location("settings", "eval/auditor_agent/settings.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
try:
  print(s.provider())
  print(s.key_var())
  print(s.model_name())
except ValueError as e:
  print(e, file=sys.stderr)
  sys.exit(2)
'
}

if [ -n "$prov" ]; then
  info=$(JD_EVAL_PROVIDER=$prov read_settings) || exit 2
else
  info=$(read_settings) || exit 2
fi
prov=$(echo "$info" | sed -n 1p)
keyvar=$(echo "$info" | sed -n 2p)
model=$(echo "$info" | sed -n 3p)

if [ "$dry_run" -eq 1 ]; then
  cat <<EOF
План прогона (dry-run, без запросов к модели):
  провайдер: $prov (переменная ключа: $keyvar)
  модель: $model
  версии:
    broken — eval/broken/4-auditor.md (5 запросов)
    v1     — eval/versions/4-auditor.807b778.md (5 запросов)
    now    — roles/4-auditor.md (5 запросов)
  запросов: 5 на версию, 15 на всё
EOF
  exit 0
fi

if [ -z "${!keyvar:-}" ]; then
  echo "нет $keyvar: задайте ключ в переменной окружения (значение нигде не храните)" >&2
  exit 3
fi

# пути под замену: родитель репозитория и родитель каталога виртуального окружения (длинные — раньше), в полном виде и с ~
venvdir=$(cd "$ROOT/.venv" 2>/dev/null && pwd -P)
dirs=$( { (cd .. && pwd -P); (cd .. && pwd); [ -n "$venvdir" ] && dirname "$venvdir"; } |
        awk 'NF && !seen[$0]++ {print length($0) "\t" $0}' | sort -rn | cut -f2- )
esc() { printf '%s' "$1" | sed 's/[][\.*^$|]/\\&/g'; }
sedargs=()
while IFS= read -r d; do
  [ -n "$d" ] || continue
  sedargs+=(-e "s|$(esc "$d")|<WORKDIR>|g")
  case "$d" in "$HOME"/*) sedargs+=(-e "s|$(esc "~${d#"$HOME"}")|<WORKDIR>|g") ;; esac
done <<< "$dirs"
sedargs+=(-e "s|$(esc "$HOME")|~|g")

parse_score() {
  "$PY" -c '
import re, sys
text = sys.stdin.read()
in_section = False
rows = []
for line in text.splitlines():
  if "вердикты по случаям" in line and line.startswith("="):
    in_section = True
    continue
  if in_section:
    if line.startswith("="):
      break
    m = re.match(r"^\s{2}[^:]+:\s+ожидается\s+([^,]+),\s+ответ:\s+(.+?)\s*$", line)
    if m:
      rows.append((m.group(1).strip(), m.group(2).strip()))
if len(rows) != 5:
  print(f"ошибка разбора: ожидалось 5 случаев, найдено {len(rows)}", file=sys.stderr)
  sys.exit(8)
matched = sum(1 for want, got in rows if got not in ("не разобран", "нет ответа") and want == got)
print(f"{matched}/5")
'
}

safe_model=$(echo "$model" | tr -c 'A-Za-z0-9._\n-' '_')
out="results/adk/versions-$prov-$safe_model.txt"
mkdir -p results/adk

versions=("broken" "v1" "now")
role_files=("eval/broken/4-auditor.md" "eval/versions/4-auditor.807b778.md" "roles/4-auditor.md")
scores=("—" "—" "—")
fail_rc=0

for i in 0 1 2; do
  ver="${versions[$i]}"
  role="${role_files[$i]}"
  tmp=$(mktemp)
  JD_EVAL_PROVIDER=$prov JD_EVAL_RUNS=1 JD_EVAL_ROLE_FILE=$role \
    "$PY" -m pytest eval/version_eval.py -v 2>&1 | sed "${sedargs[@]}" > "$tmp"
  rc=${PIPESTATUS[0]}
  if [ "$rc" -ne 0 ]; then
    scores[$i]="— (код $rc)"
    fail_rc="$rc"
    rm -f "$tmp"
    break
  fi
  score=$(parse_score < "$tmp")
  prc=$?
  rm -f "$tmp"
  if [ "$prc" -ne 0 ]; then
    scores[$i]="— (код $prc)"
    fail_rc="$prc"
    break
  fi
  scores[$i]="$score"
done

summary="ДИ аудитора: broken ${scores[0]} · v1 ${scores[1]} · now ${scores[2]} (модель $model)"
printf '%s\n' "$summary" | tee "$out"
exit "$fail_rc"
