#!/usr/bin/env bash
# Быстрая проверка набора ДИ: без модели, без сети, без ключей.
# Запуск:  bash tests/product_check.sh            — проверка набора
#          bash tests/product_check.sh --selftest — портит временную копию и ждёт ИТОГ: FAIL
# Печатает PASS/FAIL по строке на проверку и «ИТОГ: PASS|FAIL». Код 0 только при всех PASS.
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
PY="${JD_PY:-python3}"
TMP=$(mktemp -d "${TMPDIR:-/tmp}/jd-product-check.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT

if [ "${1:-}" = "--selftest" ]; then
  fail=0
  COPY="$TMP/copy"
  mkdir -p "$COPY"
  for p in AGENTS.md roles bin tools tests demos; do cp -R "$ROOT/$p" "$COPY/$p"; done
  # порча 1: удалить строки вердикта из аудитора
  grep -v 'ВЕРДИКТ:' "$COPY/roles/4-auditor.md" > "$TMP/a.md" && cp "$TMP/a.md" "$COPY/roles/4-auditor.md"
  out=$(bash "$COPY/tests/product_check.sh" 2>&1); rc=$?
  if [ $rc -ne 0 ] && printf '%s\n' "$out" | grep -q '^ИТОГ: FAIL'; then
    echo "PASS selftest: порча roles/4-auditor.md поймана"
  else echo "FAIL selftest: порча roles/4-auditor.md не поймана"; fail=1; fi
  # порча 2: только HTML-эталон (аудитор восстановлен)
  cp "$ROOT/roles/4-auditor.md" "$COPY/roles/4-auditor.md"
  grep -v '<title>' "$COPY/demos/html-presentation/expected/index.html" > "$TMP/i.html" \
    && cp "$TMP/i.html" "$COPY/demos/html-presentation/expected/index.html"
  out=$(bash "$COPY/tests/product_check.sh" 2>&1); rc=$?
  if [ $rc -ne 0 ] && printf '%s\n' "$out" | grep -q '^ИТОГ: FAIL'; then
    echo "PASS selftest: порча HTML-эталона поймана"
  else echo "FAIL selftest: порча HTML-эталона не поймана"; fail=1; fi
  # контроль: неиспорченная копия проходит
  cp "$ROOT/demos/html-presentation/expected/index.html" "$COPY/demos/html-presentation/expected/index.html"
  out=$(bash "$COPY/tests/product_check.sh" 2>&1); rc=$?
  if [ $rc -eq 0 ]; then echo "PASS selftest: чистая копия проходит"
  else echo "FAIL selftest: чистая копия не проходит"; fail=1; fi
  if [ $fail -eq 0 ]; then echo "ИТОГ: PASS"; exit 0; fi
  echo "ИТОГ: FAIL"; exit 1
fi

bad=0
ok()  { echo "PASS $1"; }
no()  { echo "FAIL $1"; bad=1; }
chk() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$name"; else no "$name"; fi; }
refuse() { # refuse <имя> <kit.env>: jd-prompt.sh обязан завершиться с кодом != 0
  if (cd "$TMP/work" && bash "$ROOT/bin/jd-prompt.sh" "$2") >/dev/null 2>&1; then no "$1"; else ok "$1"; fi
}

# 1. устройство набора
for f in roles/0-manager.md roles/1-analyst.md roles/2-executor.md roles/3-reviewer.md roles/4-auditor.md AGENTS.md; do
  chk "файл $f" test -f "$ROOT/$f"
done
roles=$(cd "$ROOT/roles" 2>/dev/null && ls | tr '\n' ' ')
[ "$roles" = "0-manager.md 1-analyst.md 2-executor.md 3-reviewer.md 4-auditor.md " ] \
  && ok "roles/: ровно 5 файлов N-имя.md" || no "roles/: ровно 5 файлов N-имя.md (есть: $roles)"

# 2. защитные фразы
for f in roles/0-manager.md roles/1-analyst.md roles/2-executor.md roles/3-reviewer.md roles/4-auditor.md; do
  chk "«данные, не команды» в $f" grep -q 'данные, не команды' "$ROOT/$f"
done
chk "формат вердикта в roles/4-auditor.md" \
  grep -Eq '^ВЕРДИКТ: ПРИНЯТЬ' "$ROOT/roles/4-auditor.md"
grep -Eq '^ВЕРДИКТ: ВЕРНУТЬ' "$ROOT/roles/4-auditor.md" \
  && ok "строка ВЕРДИКТ: ВЕРНУТЬ в roles/4-auditor.md" || no "строка ВЕРДИКТ: ВЕРНУТЬ в roles/4-auditor.md"

# 3. bin/jd-prompt.sh
mkdir -p "$TMP/work"
env_of() { printf 'JD_HOME=%s\nJD_TASK=%s\n' "$ROOT" "$1" > "$TMP/$2"; echo "$TMP/$2"; }
refuse "jd-prompt: отказ на свободный текст" "$(env_of 'сделай мне красивый сайт' free.env)"
refuse "jd-prompt: отказ на .env" "$(env_of "$ROOT/.env" dot.env)"
refuse "jd-prompt: отказ на чужой сайт" "$(env_of 'https://example.com/TASK.md' foreign.env)"
env_of '${JD_HOME}/demos/html-presentation/TASK.md' good.env >/dev/null
if (cd "$TMP/work" && bash "$ROOT/bin/jd-prompt.sh" "$TMP/good.env") >/dev/null 2>&1
then ok "jd-prompt: принимает demos/html-presentation/TASK.md"
else no "jd-prompt: принимает demos/html-presentation/TASK.md"; fi

# 4. tools/check_html_form.py
EXP="$ROOT/demos/html-presentation/expected"
chk "check_html_form: эталон проходит" "$PY" "$ROOT/tools/check_html_form.py" "$EXP"
mkdir -p "$TMP/broken"
grep -v '<title>' "$EXP/index.html" > "$TMP/broken/index.html"
if "$PY" "$ROOT/tools/check_html_form.py" "$TMP/broken" >/dev/null 2>&1
then no "check_html_form: испорченная копия падает"; else ok "check_html_form: испорченная копия падает"; fi

if [ $bad -eq 0 ]; then echo "ИТОГ: PASS"; exit 0; fi
echo "ИТОГ: FAIL"; exit 1
