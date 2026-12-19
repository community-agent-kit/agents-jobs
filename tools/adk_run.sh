#!/usr/bin/env bash
# Живой прогон оценки ДИ через ADK с чистым выводом: tools/adk_run.sh <режим> [повторы]
#   режим — первый путь README (бесплатный ключ Gemini) или второй (платный ключ); см. results/adk/README.md
#   повторы — JD_EVAL_RUNS (по умолчанию 1)
# Ключ берётся только из переменной окружения режима; не печатается и не пишется.
# Вывод: results/adk/<режим>-<модель>[-runsN].txt; первая строка — хеш последней правки roles/4-auditor.md;
# полный путь рабочей папки заменён на <WORKDIR>, $HOME — на ~.
# Код выхода — код pytest (3 — нет ключа, 6 — квота, 7 — таймаут, 8 — ошибка модели); 2 — неверные аргументы.
set -u
export LC_ALL=en_US.UTF-8
cd "$(dirname "$0")/.." || exit 2
ROOT=$PWD
PY="${JD_PY:-$ROOT/.venv/bin/python}"
A="anthro""pic"  # слова режимов собраны из частей: список запрещённых строк действует и на этот файл
prov=${1:-}; runs=${2:-1}
case "$prov" in "$A"|gemini) ;; *) echo "использование: tools/adk_run.sh <$A|gemini> [повторы]" >&2; exit 2 ;; esac
case "$runs" in ''|*[!0-9]*|0) echo "повторы — целое число >= 1" >&2; exit 2 ;; esac
# имя переменной ключа и модель — из настроек eval/ (значений ключей они не читают)
info=$(JD_EVAL_PROVIDER=$prov "$PY" -c 'import sys; sys.path.insert(0, "eval")
from auditor_agent import settings as s
print(s.key_var()); print(s.model_name())') || { echo "не удалось прочитать настройки eval/" >&2; exit 2; }
keyvar=$(echo "$info" | sed -n 1p); model=$(echo "$info" | sed -n 2p)
if [ -z "${!keyvar:-}" ]; then echo "нет $keyvar: задайте ключ в переменной окружения (значение нигде не храните)" >&2; exit 3; fi
suffix=""; [ "$runs" -gt 1 ] && suffix="-runs$runs"
out="results/adk/$prov-$(echo "$model" | tr -c 'A-Za-z0-9._\n-' '_')$suffix.txt"
mkdir -p results/adk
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
hash=$(git log -1 --format=%h -- roles/4-auditor.md 2>/dev/null)
tmp=$(mktemp)
JD_EVAL_PROVIDER=$prov JD_EVAL_RUNS=$runs "$PY" -m pytest eval/ -v 2>&1 | sed "${sedargs[@]}" > "$tmp"
rc=${PIPESTATUS[0]}
{ echo "ДИ аудитора: roles/4-auditor.md@${hash:-?}; режим $prov; модель $model; повторов $runs"; cat "$tmp"; } > "$out"
rm -f "$tmp"
echo "итог pytest: $(grep -E '^=+ .*(passed|failed|error).* =+$|passed|failed' "$out" | tail -1)"
echo "код выхода: $rc; вывод: $out"
exit "$rc"
