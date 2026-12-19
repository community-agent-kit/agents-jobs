#!/usr/bin/env bash
# Собирает из env-файла фразу-запуск для Antigravity Desktop, agy или opencode.
# Использование: bin/jd-prompt.sh [kit.env]
#
# Env-файл НЕ исполняется. Разрешены только строки JD_HOME=, JD_ENTRY=, JD_TASK=, JD_OUT=,
# комментарии и пустые строки; всё прочее (в том числе «export JD_…=») — ошибка.
# Подставляются ~ в начале и ${JD_HOME}. Если JD_HOME — ссылка https://github.com/<acc>/<repo>,
# вместо ${JD_HOME} подставляется raw-база https://raw.githubusercontent.com/<acc>/<repo>/main.
#
# JD_ENTRY, JD_TASK: raw-ссылка (raw.githubusercontent.com) или ссылка github.com/…/blob/…,
#   или существующий файл .md внутри JD_HOME или текущей папки; скрытые файлы, .env,
#   символьные ссылки и пути наружу — отказ.
# JD_OUT: относительная папка из [A-Za-z0-9_/-], не с «-», без «..».
# Свободный текст (пробелы, кавычки, $ ; | < > и т. п.) — отказ.
# Печатает одну строку. Код 1 при любой ошибке, причина — в stderr.
set -u
ENV_FILE="${1:-kit.env}"
die() { echo "FAIL $*" >&2; exit 1; }
[ -f "$ENV_FILE" ] || die "нет env-файла: $ENV_FILE"

JD_HOME=""; JD_ENTRY=""; JD_TASK=""; JD_OUT=""
n=0
while IFS= read -r line || [ -n "$line" ]; do
  n=$((n+1))
  line="${line%$'\r'}"
  case "$line" in ''|'#'*) continue;; esac
  key="${line%%=*}"; val="${line#*=}"
  [ "$key" != "$line" ] || die "$ENV_FILE:$n: нужна строка вида JD_…=значение"
  val="${val%\"}"; val="${val#\"}"; val="${val%\'}"; val="${val#\'}"
  case "$key" in
    JD_HOME) JD_HOME="$val";;
    JD_ENTRY) JD_ENTRY="$val";;
    JD_TASK) JD_TASK="$val";;
    JD_OUT) JD_OUT="$val";;
    *) die "$ENV_FILE:$n: недопустимая строка «${key}=…» (разрешены только JD_HOME, JD_ENTRY, JD_TASK, JD_OUT, без export)";;
  esac
done < "$ENV_FILE"

# expand <значение> <чем заменить ${JD_HOME}>. Без ${v//…}: не зависит от patsub_replacement (& в пути).
expand() {
  local v="$1" sub="$2" pat='${JD_HOME}' out=""
  case "$v" in '~/'*) v="$HOME/${v#\~/}";; esac
  while :; do
    case "$v" in
      *"$pat"*) out="$out${v%%"$pat"*}$sub"; v="${v#*"$pat"}";;
      *) break;;
    esac
  done
  printf '%s' "$out$v"
}
# plain <имя> <значение>: одно «слово» без пробелов и управляющих символов
plain() {
  case "$2" in
    *[[:space:]]*|*[\"\'\`\$\;\|\<\>\\\(\)\{\}\*\?\!\#]*) die "$1: свободный текст и спецсимволы запрещены: «$2»";;
  esac
}
# realpath_of <путь>: абсолютный путь без символьных ссылок в каталогах (bash 3.2, без внешних утилит)
realpath_of() { local d; d=$(cd "$(dirname "$1")" 2>/dev/null && pwd -P) || return 1; printf '%s/%s' "$d" "$(basename "$1")"; }
# ref <имя> <значение>: GitHub (raw или /blob/) или .md-файл внутри JD_HOME или текущей папки
ref() {
  local name="$1" v="$2" real root rel ok=""
  plain "$name" "$v"
  case "$v" in
    https://raw.githubusercontent.com/?*/?*/?*/?*) return 0;;
    https://github.com/?*/?*/blob/?*/?*) return 0;;
    https://github.com/*) die "$name: ссылка на github.com должна вести на файл (…/blob/…) или быть raw-ссылкой: «${v}»";;
    *://*) die "$name: разрешены только ссылки на GitHub: «${v}»";;
  esac
  case "$v" in *.md) ;; *) die "$name: локальный файл должен быть .md: «${v}»";; esac
  [ -f "$v" ] || die "$name: нет файла «${v}»"
  [ ! -L "$v" ] || die "$name: символьные ссылки запрещены: «${v}»"
  real=$(realpath_of "$v") || die "$name: не удалось разобрать путь «${v}»"
  for root in $LOCAL_ROOTS; do
    case "$real" in "$root"/*) ok="$root"; break;; esac
  done
  [ -n "$ok" ] || die "$name: файл вне набора и рабочей папки: «${v}»"
  rel="${real#"$ok"/}"
  case "/$rel" in */.*) die "$name: скрытые файлы и папки запрещены: «${v}»";; esac
}

JD_HOME=$(expand "$JD_HOME" "")
[ -n "$JD_HOME" ] || die "JD_HOME не задан"
plain JD_HOME "$JD_HOME"
JD_HOME="${JD_HOME%/}"
CWD_REAL=$(pwd -P)
case "$JD_HOME" in
  https://github.com/*)
    rest="${JD_HOME#https://github.com/}"; rest="${rest%.git}"
    case "$rest" in ?*/?*) ;; *) die "JD_HOME: нужна ссылка вида https://github.com/community-agent-kit/agents-jobs";; esac
    case "$rest" in */*/*) die "JD_HOME: нужна ссылка на корень репозитория https://github.com/community-agent-kit/agents-jobs";; esac
    base="https://raw.githubusercontent.com/$rest/main"
    LOCAL_ROOTS="$CWD_REAL" ;;
  https://raw.githubusercontent.com/?*/?*/?*)
    base="$JD_HOME"; LOCAL_ROOTS="$CWD_REAL" ;;
  *://*)
    die "JD_HOME: разрешены только ссылки на GitHub или локальный путь" ;;
  *)
    [ -f "$JD_HOME/AGENTS.md" ] || die "нет $JD_HOME/AGENTS.md"
    base=$(cd "$JD_HOME" && pwd -P)
    LOCAL_ROOTS="$base $CWD_REAL" ;;
esac
# пути с пробелами в корнях не поддерживаются (их отверг бы plain), так что список через пробел безопасен

def_entry='${JD_HOME}/AGENTS.md'
JD_ENTRY=$(expand "${JD_ENTRY:-$def_entry}" "$base");              ref JD_ENTRY "$JD_ENTRY"
JD_TASK=$(expand "${JD_TASK:-TASK.md}" "$base");                  ref JD_TASK "$JD_TASK"
JD_OUT="${JD_OUT:-out}"
case "$JD_OUT" in
  *[!A-Za-z0-9_/-]*|-*|/*|'') die "JD_OUT: только относительная папка из [A-Za-z0-9_/-], не с «-» и не с «/»: «${JD_OUT}»";;
  *..*) die "JD_OUT: без «..»: «${JD_OUT}»";;
esac

echo "Загрузи, прочитай, работай, не болтай. Набор ДИ: $JD_ENTRY (роли: $base/roles/1-analyst.md … $base/roles/4-auditor.md). Задача: $JD_TASK. Результаты ролей пиши в $JD_OUT/. Субагентов не запускай, роли по очереди."
