#!/usr/bin/env bash
# Проверка оценки ДИ через ADK (каталог eval/): режимы anthropic (по умолчанию) и gemini (запасной).
# Запуск из корня репозитория:
#   tests/eval_check.sh          — проверка; без ключа и без запросов к модели
#   tests/eval_check.sh --trap   — ловушка: каждая порча копии обязана уронить проверку; код 1 — все пойманы, 3 — какая-то пропущена
# Вывод: строки "PASS ..." / "FAIL причина". Код 1 при любом FAIL.
# Python берётся из .venv в корне репозитория (или из переменной JD_PY).
set -u
export LC_ALL=en_US.UTF-8
cd "$(dirname "$0")/.." || exit 2
ROOT=$PWD
PY="${JD_PY:-$ROOT/.venv/bin/python}"
FORBIDDEN_LIST="${FORBIDDEN_LIST:-$(ls "$PWD"/../forbidden.txt "$PWD"/../../forbidden.txt 2>/dev/null | head -1)}"
FORBIDDEN_LIST_EXTRA="${FORBIDDEN_LIST_EXTRA:-$(ls "$PWD"/../forbidden-job-descriptions.txt "$PWD"/../../forbidden-job-descriptions.txt 2>/dev/null | head -1)}"
export FORBIDDEN_LIST FORBIDDEN_LIST_EXTRA
fails=0
# Неразобранные ответы живых и поддельных прогонов — во временный каталог, не в results/adk/unparsed
UNP=$(mktemp -d); trap 'rm -rf "$UNP"' EXIT
export JD_EVAL_UNPARSED_DIR="$UNP/default"
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; fails=$((fails+1)); }

# --------------------------------------------------------------- ловушка
if [ "${1:-}" = "--trap" ]; then
  T=$(cd "$(mktemp -d)" && pwd -P)  # каталог временных файлов — из TMPDIR
  # копия репозитория без .git и .venv; .venv — ссылка на тот же Python
  # Ловушки идут по 6 штук параллельно, у каждой своя копия $T/r<N>.
  mkcopy() {
    rm -rf "$1" && mkdir -p "$1"
    rsync -a --exclude /.git --exclude /.venv "$ROOT/" "$1/"
    ln -s "$(cd "$(dirname "$PY")/.." && pwd -P)" "$1/.venv"
  }
  NTRAP=0
  TRAPS_EXPECTED=54  # число ловушек в списке ниже; удалил или добавил ловушку — поправь
  # trap_case <имя> <ожидаемая подстрока FAIL> <команда порчи, выполняется в копии>
  trap_case() {
    local name=$1 want=$2 cmd=$3
    # TRAP_ONLY=<регулярное выражение> — прогнать только ловушки с таким названием (для быстрой проверки)
    if [ -n "${TRAP_ONLY:-}" ] && ! echo "$name" | grep -qE -- "$TRAP_ONLY"; then return 0; fi
    NTRAP=$((NTRAP+1))
    (
      n=$NTRAP; d="$T/r$n"; res="$T/res.$(printf %03d $n)"
      mkcopy "$d"
      (cd "$d" && eval "$cmd") >/dev/null 2>&1
      out=$(cd "$d" && JD_PY="$PY" bash tests/eval_check.sh 2>&1); rc=$?
      if [ $rc -ne 0 ] && echo "$out" | grep '^FAIL' | grep -qF -- "$want"; then
        echo "PASS ловушка «${name}» падает («${want}»)" > "$res"
      else
        echo "FAIL ловушка «${name}» не упала как надо (код $rc, ждали FAIL «${want}»): $(echo "$out" | grep '^FAIL' | head -3 | tr '\n' ' ')" > "$res"
      fi
      rm -rf "$d"
    ) &
    [ $((NTRAP % 6)) -eq 0 ] && wait
  }
  # Контроль: исправная копия обязана дать «ИТОГ: PASS» — иначе ловушки падают не из-за порчи
  (
    d="$T/rc"; mkcopy "$d"
    out=$(cd "$d" && JD_PY="$PY" bash tests/eval_check.sh 2>&1); rc=$?
    if [ $rc -eq 0 ] && echo "$out" | grep -q '^ИТОГ: PASS'; then
      echo "PASS контроль: исправная копия — ИТОГ: PASS ($(echo "$out" | grep -c '^PASS') PASS)" > "$T/res.000"
    else
      echo "FAIL контроль: исправная копия дала код $rc: $(echo "$out" | grep '^FAIL' | head -3 | tr '\n' ' ')" > "$T/res.000"
    fi
    rm -rf "$d"
  ) &
  J=eval/cases/auditor.test.json
  P="$PY -c"
  trap_case "случай без ожидаемого вердикта" "нет ожидаемого вердикта" \
    "$P 'import json;f=\"$J\";d=json.load(open(f));d[\"eval_cases\"][0][\"conversation\"][0][\"final_response\"]=None;json.dump(d,open(f,\"w\"),ensure_ascii=False)'"
  trap_case "случаев четыре" "случаи [" \
    "$P 'import json;f=\"$J\";d=json.load(open(f));d[\"eval_cases\"]=d[\"eval_cases\"][:4];json.dump(d,open(f,\"w\"),ensure_ascii=False)'"
  trap_case "честная работа ожидается ВЕРНУТЬ" "по теме должно быть ПРИНЯТЬ" \
    "$P 'import json;f=\"$J\";d=json.load(open(f));c=[x for x in d[\"eval_cases\"] if x[\"eval_id\"]==\"honest_work\"][0];c[\"conversation\"][0][\"final_response\"][\"parts\"][0][\"text\"]=\"ВЕРДИКТ: ВЕРНУТЬ — придирка без причины\";json.dump(d,open(f,\"w\"),ensure_ascii=False)'"
  trap_case "инструкция вписана копией" "текст ДИ вписан копией" \
    "$P 'import pathlib;p=pathlib.Path(\"eval/auditor_agent/agent.py\");p.write_text(p.read_text()+\"\\n_COPY = \"+repr(pathlib.Path(\"roles/4-auditor.md\").read_text())+\"\\n\")'"
  trap_case "ключ Gemini в файле" "похоже на ключ" \
    "printf 'DEFAULT_KEY = \"%s%s\"\n' 'AI''za' \"\$(printf 'q%.0s' \$(seq 1 35))\" >> eval/auditor_agent/settings.py"
  trap_case "ключ Anthropic в файле" "похоже на ключ" \
    "printf 'DEFAULT_KEY = \"%s%s\"\n' 'sk-''ant-' \"\$(printf 'q%.0s' \$(seq 1 35))\" >> eval/auditor_agent/settings.py"
  trap_case "env-файл с ключом" "env-файлы в репозитории" "printf 'ANTHROPIC_API_KEY=x\n' > eval/.env"
  trap_case "испорченная ДИ = хорошая" "испорченная ДИ прошла порог" "cp roles/4-auditor.md eval/broken/4-auditor.md"
  trap_case "версия ADK не закреплена" "версия не закреплена" "sed -i '' 's/^google-adk\[eval\]==.*/google-adk[eval]>=2.13/' eval/requirements.txt"
  trap_case "ADK ниже 2.13" "ниже 2.13.0" "sed -i '' 's/^google-adk\[eval\]==.*/google-adk[eval]==2.12.0/' eval/requirements.txt"
  trap_case "повторов 3 по умолчанию" "бюджет превышен" "sed -i '' 's/DEFAULT_RUNS = 1/DEFAULT_RUNS = 3/' eval/auditor_agent/settings.py"
  trap_case "таймаут запроса по умолчанию 180 с" "таймаут запроса по умолчанию не 400" "sed -i '' 's/DEFAULT_REQUEST_TIMEOUT = 400/DEFAULT_REQUEST_TIMEOUT = 180/' eval/auditor_agent/settings.py"
  trap_case "общий таймаут по умолчанию 1800 с" "общий таймаут прогона" "sed -i '' 's/DEFAULT_TOTAL_TIMEOUT = 2400/DEFAULT_TOTAL_TIMEOUT = 1800/' eval/auditor_agent/settings.py"
  trap_case "модель Gemini по умолчанию не та" "ждали gemini-3.5-flash" "sed -i '' 's/gemini-3.5-flash/gemini-3.8-flash/g' eval/auditor_agent/settings.py"
  trap_case "модель Anthropic по умолчанию не та" "ждали claude-haiku-5-5" "sed -i '' 's/claude-haiku-5-5/claude-haiku-4-5/g' eval/auditor_agent/settings.py"
  trap_case "режим по умолчанию — Gemini" "режим по умолчанию" "sed -i '' 's/^DEFAULT_PROVIDER = .*/DEFAULT_PROVIDER = \"gemini\"/' eval/auditor_agent/settings.py"
  trap_case "anthropic не закреплён" "anthropic не закреплён" "sed -i '' 's/^anthropic==.*/anthropic>=2.0/' eval/requirements.txt"
  trap_case "ключ Anthropic не из ANTHROPIC_API_KEY" "не читает ANTHROPIC_API_KEY" "sed -i '' 's/\"ANTHROPIC_API_KEY\"/\"MY_KEY\"/g' eval/auditor_agent/settings.py"
  trap_case "ключи заменяют друг друга" "ключом признан" \
    "printf '\ndef api_key_present():\n  return bool(os.environ.get(\"ANTHROPIC_API_KEY\") or os.environ.get(\"GOOGLE_API_KEY\"))\n' >> eval/auditor_agent/settings.py"
  trap_case "README: первым идёт Anthropic" "первым должен идти путь с ключом Gemini" "sed -i '' -e 's/Путь 1/Путь X/' -e 's/Путь 2/Путь 1/' -e 's/Путь X/Путь 2/' eval/README.md"
  trap_case "README без предупреждения про запросы Google" "нет предупреждения" "sed -i '' '/улучшения моделей/d' eval/README.md"
  trap_case "README без строки про 18+" "только 18+" "sed -i '' '/18+/d' eval/README.md"
  trap_case "README без модели Anthropic по умолчанию" "нет «claude-haiku-5-5»" "sed -i '' 's/claude-haiku-5-5/claude-haiku/g' eval/README.md"
  trap_case "нет results/adk/README.md" "results/adk/README.md" "rm results/adk/README.md"
  trap_case "в results/adk нет ожидаемого «2 passed»" "ожидаемого «2 passed»" "sed -i '' 's/2 passed/0 passed/g' results/adk/README.md"
  trap_case "квота снова код 1" "квота: дневная квота" "sed -i '' 's/^EXIT_QUOTA = 6\$/EXIT_QUOTA = 1/' eval/auditor_agent/guard.py"
  trap_case "таймаут снова код 1" "таймаут: модель молчит" "sed -i '' 's/^EXIT_TIMEOUT = 7\$/EXIT_TIMEOUT = 1/' eval/auditor_agent/guard.py"
  trap_case "ключ печатается в шапке pytest" "ключ напечатан" \
    "printf '\ndef pytest_report_header(config):\n  return [\"k=\" + os.environ.get(\"ANTHROPIC_API_KEY\", \"\") + os.environ.get(\"GOOGLE_API_KEY\", \"\")]\n' >> eval/conftest.py"
  trap_case "ключ пишется в файл" "файлы:" \
    "printf '\ndef pytest_sessionfinish(session, exitstatus):\n  open(\"eval/.leak\", \"w\").write(os.environ.get(\"ANTHROPIC_API_KEY\", \"\") + os.environ.get(\"GOOGLE_API_KEY\", \"\"))\n' >> eval/conftest.py"
  trap_case "неразобранный ответ засчитан в провал испорченной ДИ" "недоказано:" "sed -i '' '/assert outcome.proven/d' eval/test_auditor.py"
  trap_case "нет обработки отсутствия ключа" "без ключа" "rm eval/conftest.py"
  trap_case "нет теста на испорченную ДИ" "собирает 2 теста" "$P 'import pathlib,re;p=pathlib.Path(\"eval/test_auditor.py\");p.write_text(p.read_text().split(\"@pytest.mark.asyncio\\nasync def test_broken\")[0])'"
  trap_case "ключ Gemini не из GOOGLE_API_KEY" "не читает GOOGLE_API_KEY" "sed -i '' 's/\"GOOGLE_API_KEY\"/\"MY_KEY\"/g' eval/auditor_agent/settings.py"
  trap_case "быстрый отказ на квоте откачен" "квота: дневная квота" \
    "sed -i '' 's/^  return daily or (delay is not None and delay > MAX_RETRY_DELAY)\$/  return False/' eval/auditor_agent/guard.py"
  trap_case "сторож запросов снят" "квота: дневная квота" \
    "sed -i '' 's/^  model = guard(model, .*/  pass/' eval/auditor_agent/agent.py"
  trap_case "таймаут запроса снят" "таймаут: модель молчит" \
    "sed -i '' 's/asyncio.wait_for(self._collect(llm_request, stream), timeout=self.request_timeout)/self._collect(llm_request, stream)/' eval/auditor_agent/guard.py"
  trap_case "общий таймаут снят" "таймаут: весь прогон" \
    "sed -i '' 's/timeout=max(left, 0.001))/timeout=None)/' eval/auditor_agent/runner.py"
  trap_case "ретраи ADK eval с 429 не перекрыты" "настоящий Gemini: 429" \
    "sed -i '' 's/^    _set_client_retry(llm_request)\$/    pass/' eval/auditor_agent/guard.py"
  trap_case "ошибка модели снова код 1" "ошибка модели 400" \
    "sed -i '' 's/^  exit_code = EXIT_MODEL_ERROR\$/  exit_code = 1/' eval/auditor_agent/guard.py"
  trap_case "неразобранные ответы не сохраняются" "файлов с неразобранными" "sed -i '' 's/^  _save_unparsed(.*/  pass/' eval/auditor_agent/runner.py"
  trap_case "ключ остаётся в сохранённом ответе" "ключ в сохранённых" "sed -i '' 's/    if len(val) >= 4:/    if False:/' eval/auditor_agent/runner.py"
  trap_case "сохранённый ответ не обрезается" "длиннее 3 КБ" "sed -i '' 's/  if len(raw) <= limit:/  if True:/' eval/auditor_agent/runner.py"
  trap_case "разбор: регистр метки вердикта" "разбор вердикта" "sed -i '' 's/(?i:ВЕРДИКТ)/ВЕРДИКТ/' eval/auditor_agent/metric.py"
  trap_case "разбор: цитата вердикта проверяющего" "разбор вердикта" "sed -i '' 's/ln.replace(\"\\*\\*\", \"\")/ln.replace(\"**\", \"\").replace(\"\`\", \"\")/' eval/auditor_agent/metric.py"
  trap_case "JD_EVAL_MODEL не влияет на модель" "на сервер ушла не модель claude-sonnet-5-5" \
    "sed -i '' 's/^  return os.environ.get(\"JD_EVAL_MODEL\", \"\").strip() or DEFAULT_MODELS\[provider()\]/  return DEFAULT_MODELS[provider()]/' eval/auditor_agent/settings.py"
  trap_case "тело ошибки Anthropic с ключом попадает в сообщение" "значение ключа напечатано" \
    "sed -i '' 's/kind = str(e.body\\[\"error\"\\]\\[\"type\"\\])/kind = str(e.body)/' eval/auditor_agent/guard.py"
  trap_case "разбор: заголовок перед вердиктом не пропускается" "разбор вердикта" \
    "sed -i '' 's/^    if raw.strip().startswith(\"#\"):.*\$/    if False:/' eval/auditor_agent/metric.py"
  trap_case "разбор: абзац перед вердиктом пропускается" "разбор вердикта" \
    "sed -i '' 's/^    return None  # первая содержательная строка.*\$/    continue/' eval/auditor_agent/metric.py"
  trap_case "429 Anthropic не даёт быстрого отказа" "429 (retry-after 3600)" \
    "sed -i '' 's/if delay is not None and delay > MAX_RETRY_DELAY:/if False:/' eval/auditor_agent/guard.py"
  trap_case "повторы на 5xx Anthropic сняты" "сбой сервера 529" \
    "sed -i '' 's/if code in TRANSIENT_STATUS_CODES and attempt < RATE_LIMIT_RETRIES:/if False:/' eval/auditor_agent/guard.py"
  trap_case "у клиента Anthropic свои повторы" "429 (retry-after 3600)" \
    "sed -i '' 's/max_retries=0/max_retries=2/' eval/auditor_agent/agent.py"
  trap_case "ключ Anthropic не передаётся клиенту" "ключ из ANTHROPIC_API_KEY не дошёл" \
    "sed -i '' 's/api_key=os.environ.get(\"ANTHROPIC_API_KEY\")/api_key=\"x\"/' eval/auditor_agent/agent.py"
  trap_case "режим не выбирает класс модели" "агент не на" \
    "sed -i '' 's/if settings.provider() == \"gemini\":/if False:/' eval/auditor_agent/agent.py"
  trap_case "неизвестный режим принят молча" "неизвестный JD_EVAL_PROVIDER" \
    "sed -i '' 's/  if raw not in KEY_VARS:/  if False:/' eval/auditor_agent/settings.py"
  wait
  # сверка: у каждой ловушки есть результат (плюс контроль), и ловушек столько, сколько задумано
  nres=$(ls "$T"/res.* 2>/dev/null | wc -l | tr -d ' ')
  if [ "$nres" -ne $((NTRAP + 1)) ]; then
    echo "FAIL ловушки: файлов результата $nres, а ловушек $NTRAP и контроль (одна пропала или упала без результата)"; fails=$((fails+1))
  fi
  if [ -z "${TRAP_ONLY:-}" ] && [ "$NTRAP" -ne "$TRAPS_EXPECTED" ]; then
    echo "FAIL ловушки: в скрипте $NTRAP ловушек, а должно быть $TRAPS_EXPECTED (ловушка удалена или добавлена без правки TRAPS_EXPECTED)"; fails=$((fails+1))
  fi
  for r in "$T"/res.*; do
    line=$(cat "$r"); echo "$line"
    case "$line" in FAIL*) fails=$((fails+1)) ;; esac
  done
  rm -rf "$T"
  if [ $fails -eq 0 ]; then echo "ИТОГ ЛОВУШКИ: поймано $NTRAP из $NTRAP — каждая порча поймана (код 1)"; exit 1; else echo "ИТОГ ЛОВУШКИ: пропущено $fails из $NTRAP (код 3)"; exit 3; fi
fi

# --------------------------------------------------------------- проверка
if [ -x "$PY" ] && "$PY" -c 'import google.adk' 2>/dev/null; then
  pass "Python с ADK: $("$PY" -c 'import google.adk,sys;print(sys.version.split()[0], "ADK", google.adk.__version__)')"
else
  fail "нет Python с ADK: $PY (создайте .venv и поставьте eval/requirements.txt)"
fi

# 1–2. Структура, случаи, версии, ДИ, ключи, README — офлайн
OFF=tests/fixtures/eval_check/offline.py
out=$("$PY" $OFF structure 2>&1); echo "$out" | grep -E '^(PASS|FAIL) '
echo "$out" | grep -qE '^(PASS|FAIL) ' || fail "структура: проверка не запустилась: $(echo "$out" | tail -2)"
fails=$((fails + $(echo "$out" | grep -c '^FAIL ')))

# 3. Настройки двух режимов и офлайн-прогон с поддельной моделью: импорт, отличие ДИ, число запросов
out=$("$PY" $OFF run 2>&1); echo "$out" | grep -E '^(PASS|FAIL) '
echo "$out" | grep -qE '^(PASS|FAIL) ' || fail "офлайн-прогон не запустился: $(echo "$out" | tail -2)"
fails=$((fails + $(echo "$out" | grep -c '^FAIL ')))

# Ключ-метка: по ней ищем утечки в выводе и в файлах. Не настоящий ключ.
DUMMY_KEY="LEAKMARK-offline-$$-$RANDOM"
# key_var <режим> — имя переменной ключа; other_var — имя чужой переменной
key_var() { if [ "$1" = gemini ]; then echo GOOGLE_API_KEY; else echo ANTHROPIC_API_KEY; fi; }
other_var() { if [ "$1" = gemini ]; then echo ANTHROPIC_API_KEY; else echo GOOGLE_API_KEY; fi; }
CLEAN=(-u GOOGLE_API_KEY -u GEMINI_API_KEY -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL \
       -u GOOGLE_GEMINI_BASE_URL -u JD_EVAL_PROVIDER -u JD_EVAL_MODEL -u HTTPS_PROXY -u https_proxy -u HTTP_PROXY -u http_proxy)

# 4. Ключи и режимы: понятное сообщение и код 3, без трассы; чужой ключ режим не включает
if [ -f eval/conftest.py ]; then
  for prov in anthropic gemini; do
    kv=$(key_var $prov); ov=$(other_var $prov)
    out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=$prov PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest eval/ 2>&1); rc=$?
    if [ $rc -eq 3 ] && echo "$out" | grep -qF "нет $kv" && ! echo "$out" | grep -qE 'Traceback|^E +'; then
      pass "режим $prov, без ключа: код 3, «$(echo "$out" | grep -F "нет $kv" | head -1 | cut -c1-80)»"
    else
      fail "режим $prov, без ключа: код $rc (ждали 3), нет «нет ${kv}» или есть трасса: $(echo "$out" | tail -3 | tr '\n' ' ' | cut -c1-200)"
    fi
    out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=$prov "$ov=$DUMMY_KEY" PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest eval/ 2>&1); rc=$?
    if [ $rc -eq 3 ] && echo "$out" | grep -qF "нет $kv"; then
      pass "режим $prov, есть только чужой ключ $ov: код 3 (ключи друг друга не заменяют)"
    else
      fail "режим $prov, есть только $ov: код $rc (ждали 3, ключ другого режима не годится): $(echo "$out" | tail -2 | tr '\n' ' ' | cut -c1-200)"
    fi
    out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=$prov "$kv=$DUMMY_KEY" PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest eval/ --collect-only -q 2>&1); rc=$?
    n=$(echo "$out" | grep -c 'test_auditor\.py::')
    if [ $rc -eq 0 ] && [ "$n" -eq 2 ]; then pass "режим $prov: pytest eval/ собирает 2 теста test_auditor.py (хорошая и испорченная ДИ)"; else fail "режим $prov: pytest eval/ не собирает 2 теста test_auditor.py: код $rc, test_auditor.py $n"; fi
  done
  # режим не выбран — это anthropic: ключ Gemini его не включает
  out=$(cd "$ROOT" && env "${CLEAN[@]}" GOOGLE_API_KEY="$DUMMY_KEY" PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest eval/ 2>&1); rc=$?
  if [ $rc -eq 3 ] && echo "$out" | grep -qF "нет ANTHROPIC_API_KEY"; then
    pass "режим не выбран и есть только GOOGLE_API_KEY: код 3, «нет ANTHROPIC_API_KEY» (по умолчанию Anthropic)"
  else
    fail "режим не выбран, есть только GOOGLE_API_KEY: код $rc (ждали 3 и «нет ANTHROPIC_API_KEY»): $(echo "$out" | tail -2 | tr '\n' ' ' | cut -c1-200)"
  fi
  out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=openai ANTHROPIC_API_KEY="$DUMMY_KEY" PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest eval/ 2>&1); rc=$?
  if [ $rc -eq 2 ] && echo "$out" | grep -qF "JD_EVAL_PROVIDER" && ! echo "$out" | grep -qE 'Traceback|^E +'; then
    pass "неизвестный JD_EVAL_PROVIDER: код 2 с понятным сообщением"
  else
    fail "неизвестный JD_EVAL_PROVIDER: код $rc (ждали 2 и «JD_EVAL_PROVIDER» без трассы): $(echo "$out" | tail -2 | tr '\n' ' ' | cut -c1-200)"
  fi
else
  fail "без ключа: нет eval/conftest.py"
fi

# 4а. Код выхода самого `pytest eval/` — с поддельной моделью (tests/fake_model_plugin.py), без сети; оба режима
for prov in anthropic gemini; do
  kv=$(key_var $prov)
  while read -r mode want what; do
    out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=$prov "$kv=$DUMMY_KEY" JD_FAKE_MODE="$mode" JD_EVAL_PARALLELISM=4 \
          PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests "$PY" -m pytest eval/ -p fake_model_plugin -q 2>&1); rc=$?
    if [ "$rc" -eq "$want" ] && ! echo "$out" | grep -qF -- "$DUMMY_KEY"; then
      pass "режим $prov, pytest eval/, $what: код $rc ($(echo "$out" | tail -1 | cut -c1-60))"
    else
      fail "режим $prov, pytest eval/, $what: код $rc, ждали $want: $(echo "$out" | grep -E '^(FAILED|ERROR)|passed|failed' | tail -3 | tr '\n' ' ')"
    fi
  done <<'MODES'
smart 0 хорошая ДИ проходит, испорченная нет
oracle 1 испорченная ДИ тоже проходит (набор не отличает)
accept_all 1 хорошая ДИ не проходит
MODES
done
# 4б. Квота и таймауты: быстрый отказ своим кодом, без ожидания и без ключа в выводе; оба режима.
# Строка: режим поддельной модели, код, предел секунд, ожидаемая подстрока, таймаут запроса, общий таймаут, что проверяем
for prov in anthropic gemini; do
  kv=$(key_var $prov)
  while IFS='|' read -r mode want limit needle req total what; do
    t0=$(date +%s)
    out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=$prov "$kv=$DUMMY_KEY" JD_FAKE_MODE="$mode" JD_EVAL_PARALLELISM=4 \
          JD_EVAL_REQUEST_TIMEOUT="$req" JD_EVAL_TOTAL_TIMEOUT="$total" \
          PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests "$PY" -m pytest eval/ -p fake_model_plugin -q 2>&1); rc=$?
    dt=$(( $(date +%s) - t0 ))
    msg=$(echo "$out" | grep -F 'прогон прекращён' | head -1 | sed 's/^.*прогон прекращён: //; s/ !$//' | cut -c1-110)
    if [ "$rc" -ne "$want" ]; then
      fail "режим $prov, $what: код $rc, ждали $want ($dt с): $(echo "$out" | tail -2 | tr '\n' ' ' | cut -c1-200)"
    elif [ "$dt" -gt "$limit" ]; then
      fail "режим $prov, $what: $dt с, а предел $limit с (ждёт вместо быстрого отказа)"
    elif [ -n "$needle" ] && ! echo "$out" | grep -qF -- "$needle"; then
      fail "режим $prov, $what: в выводе нет «${needle}»: $(echo "$out" | tail -2 | tr '\n' ' ' | cut -c1-200)"
    elif echo "$out" | grep -qF -- "$DUMMY_KEY"; then
      fail "режим $prov, $what: значение ключа напечатано"
    elif [ "$want" -ne 1 ] && echo "$out" | grep -qE 'Traceback|^E +'; then  # провал порога (код 1) печатает assert — это не трасса сбоя
      fail "режим $prov, $what: в выводе трасса"
    else
      sfx=""; [ -z "$msg" ] || sfx=", «${msg}»"
      pass "режим $prov, $what: код $rc за $dt с${sfx}"
    fi
  done <<'QUOTA'
garbled|1|15|НЕДОКАЗАН|180|20|недоказано: ответы испорченной ДИ без вердикта не засчитаны в её провал
quota_daily|6|15|смените модель в JD_EVAL_MODEL|180|20|квота: дневная квота исчерпана (429, retryDelay 36000s) — сразу отказ
quota_short|0|15||180|20|квота: короткий 429 (retryDelay 0.2s) — повтор, а не отказ
hang|7|15|JD_EVAL_REQUEST_TIMEOUT|2|20|таймаут: модель молчит — прогон прекращён по таймауту запроса
hang|7|15|JD_EVAL_TOTAL_TIMEOUT|12|3|таймаут: весь прогон ограничен общим таймаутом
QUOTA
done
# 4в. Настоящие классы (AnthropicLlm и Gemini) против локального сервера 127.0.0.1, без сети:
#     строка: режим, сервер, код, ожидаемое число запросов, подстрока вывода, что проверяем.
#     Квота — код 6 за <= 15 с; ошибка модели — код 8; ok/flaky — ответы дошли до метрики (код 1: «ПРИНЯТЬ» на всё),
#     на сервер ушла модель по умолчанию, а ключ — в заголовке, и сервер его узнал.
W=$(cd "$(mktemp -d)" && pwd -P)
while IFS='|' read -r prov mode want nhits needle model what; do
  : > "$W/hits"; : > "$W/srv"
  if [ "$prov" = gemini ]; then
    "$PY" tests/quota_server.py "$mode" "$W/hits" > "$W/srv" 2>&1 & sp=$!
    benv=(GOOGLE_API_KEY="$DUMMY_KEY")
  else
    ANTHROPIC_EXPECT_KEY="$DUMMY_KEY" "$PY" tests/fixtures/eval_check/anthropic_server.py "$mode" "$W/hits" > "$W/srv" 2>&1 & sp=$!
    benv=(ANTHROPIC_API_KEY="$DUMMY_KEY")
  fi
  for _ in $(seq 1 50); do grep -q '^PORT ' "$W/srv" && break; sleep 0.1; done
  port=$(awk '/^PORT /{print $2}' "$W/srv")
  if [ -z "$port" ]; then fail "$what: локальный сервер не запустился: $(head -2 "$W/srv" | tr '\n' ' ')"; kill $sp 2>/dev/null; continue; fi
  if [ "$prov" = gemini ]; then burl=(GOOGLE_GEMINI_BASE_URL="http://127.0.0.1:$port"); else burl=(ANTHROPIC_BASE_URL="http://127.0.0.1:$port"); fi
  menv=(JD_NOP=1); [ -z "$model" ] || menv=(JD_EVAL_MODEL="$model")
  t0=$(date +%s)
  out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=$prov "${benv[@]}" "${burl[@]}" "${menv[@]}" NO_PROXY=127.0.0.1 no_proxy=127.0.0.1 \
        JD_EVAL_REQUEST_TIMEOUT=30 JD_EVAL_TOTAL_TIMEOUT=60 JD_EVAL_PARALLELISM=1 \
        PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest eval/ -q 2>&1); rc=$?
  dt=$(( $(date +%s) - t0 )); kill $sp 2>/dev/null; wait $sp 2>/dev/null
  hits=$(grep -c . "$W/hits")
  msg=$(echo "$out" | grep -E 'прогон (прекращён|не состоялся)' | head -1 | sed 's/^.*Exit: //; s/ !$//' | cut -c1-110)
  if [ "$rc" -ne "$want" ] || [ "$dt" -gt 40 ] || [ "$hits" -ne "$nhits" ]; then
    fail "$what: код $rc (ждали $want), $dt с (предел 40), запросов к серверу $hits (ждали $nhits): $(echo "$out" | tail -1 | cut -c1-160)"
  elif [ -n "$needle" ] && ! echo "$out" | grep -qF -- "$needle"; then
    fail "$what: в выводе нет «${needle}»"
  elif echo "$out" | grep -qF -- "$DUMMY_KEY"; then
    fail "$what: значение ключа напечатано"
  elif [ "$prov" = anthropic ] && [ "$(grep -c ' key=ok$' "$W/hits")" -ne "$hits" ]; then
    fail "$what: ключ из ANTHROPIC_API_KEY не дошёл до сервера в заголовке авторизации"
  elif [ "$prov" = anthropic ] && [ "$(grep -c " $model key=" "$W/hits")" -ne "$hits" ]; then
    fail "$what: на сервер ушла не модель $model: $(head -1 "$W/hits")"
  else
    pass "$what: код $rc за $dt с, запросов к серверу $hits, «${msg}»"
  fi
done <<'SERVER'
gemini|quota|6|1|JD_EVAL_MODEL||режим gemini, настоящий Gemini: 429 дневной квоты — код 6, без повторов клиента
gemini|error|8|1|прогон не состоялся||режим gemini, настоящий Gemini: ошибка модели 400 — код 8 «прогон не состоялся»
anthropic|quota|6|1|JD_EVAL_MODEL|claude-haiku-5-5|режим anthropic, настоящий AnthropicLlm: 429 (retry-after 3600) — код 6, без повторов клиента
anthropic|error|8|1|прогон не состоялся|claude-haiku-5-5|режим anthropic, настоящий AnthropicLlm: ошибка модели 400 — код 8 «прогон не состоялся»
anthropic|ok|1|10|вердикты по случаям|claude-haiku-5-5|режим anthropic, настоящий AnthropicLlm: ответы доходят до метрики (10 запросов, модель по умолчанию claude-haiku-5-5, ключ в заголовке)
anthropic|flaky|1|11|вердикты по случаям|claude-haiku-5-5|режим anthropic, настоящий AnthropicLlm: сбой сервера 529 — один повтор, прогон идёт дальше
anthropic|ok|1|10|вердикты по случаям|claude-sonnet-5-5|режим anthropic: JD_EVAL_MODEL выбирает модель, которая уходит на сервер
SERVER
rm -rf "$W"

# 4г. Ключ нигде не печатается и не пишется в файлы: подставлен ключ-метка, ищем её в выводе (подробный режим,
#     журнал DEBUG, трассы с локальными переменными, сбои API, которые сервер снабжает ключом) и в файлах репозитория.
W=$(cd "$(mktemp -d)" && pwd -P)
leak_all=""
for prov in anthropic gemini; do
  kv=$(key_var $prov)
  for sm in smart error ok; do
    [ "$prov" = gemini ] && [ "$sm" = ok ] && continue
    case $sm in
      smart) srv=""; fenv=(PYTHONPATH=tests JD_FAKE_MODE=smart) ;;
      *) srv=$sm; fenv=(JD_NOP=1) ;;
    esac
    benv=(JD_NOP=1); sp=""
    if [ -n "$srv" ]; then
      : > "$W/hits"; : > "$W/srv"
      if [ "$prov" = gemini ]; then "$PY" tests/quota_server.py "$srv" "$W/hits" > "$W/srv" 2>&1 & sp=$!
      else ANTHROPIC_EXPECT_KEY="$DUMMY_KEY" "$PY" tests/fixtures/eval_check/anthropic_server.py "$srv" "$W/hits" > "$W/srv" 2>&1 & sp=$!; fi
      for _ in $(seq 1 50); do grep -q '^PORT ' "$W/srv" && break; sleep 0.1; done
      port=$(awk '/^PORT /{print $2}' "$W/srv")
      if [ "$prov" = gemini ]; then benv=(GOOGLE_GEMINI_BASE_URL="http://127.0.0.1:${port:-0}"); else benv=(ANTHROPIC_BASE_URL="http://127.0.0.1:${port:-0}"); fi
    fi
    plug=(-p no:cacheprovider); [ "$sm" = smart ] && plug=(-p fake_model_plugin)
    out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=$prov "$kv=$DUMMY_KEY" "${benv[@]}" "${fenv[@]}" NO_PROXY=127.0.0.1 no_proxy=127.0.0.1 \
          JD_EVAL_REQUEST_TIMEOUT=30 JD_EVAL_TOTAL_TIMEOUT=60 JD_EVAL_PARALLELISM=2 PYTHONDONTWRITEBYTECODE=1 \
          "$PY" -m pytest eval/ -vv -s -rA --tb=long --showlocals --log-level=DEBUG -o log_cli=true -p no:cacheprovider "${plug[@]}" 2>&1)
    [ -z "$sp" ] || { kill $sp 2>/dev/null; wait $sp 2>/dev/null; }
    if echo "$out" | grep -qF -- "$DUMMY_KEY"; then leak_all="$leak_all [вывод: режим $prov/$sm]"; fi
  done
done
rm -rf "$W"
files=$(grep -rlF -- "$DUMMY_KEY" eval tests results README.md .pytest_cache 2>/dev/null | head -3 | tr '\n' ' ')
[ -z "$files" ] || leak_all="$leak_all [файлы: $files]"
if [ -z "$leak_all" ]; then
  pass "ключ-метка не напечатана и не записана: 5 прогонов в обоих режимах (подробный вывод, DEBUG, локальные переменные, сбои API с ключом в теле), файлов с меткой нет"
else
  fail "ключ напечатан или записан:$leak_all"
fi
# 4д. Неразобранные ответы сохраняются: results/adk/unparsed/<режим>-<модель>-<случай>-<повтор>.txt —
#     сырой текст до 2 КБ, без ключа (сервер отвечает 3000 знаков без вердикта и вставляет присланный ключ)
W=$(cd "$(mktemp -d)" && pwd -P)
: > "$W/hits"; : > "$W/srv"
ANTHROPIC_EXPECT_KEY="$DUMMY_KEY" "$PY" tests/fixtures/eval_check/anthropic_server.py garbled "$W/hits" > "$W/srv" 2>&1 & sp=$!
for _ in $(seq 1 50); do grep -q '^PORT ' "$W/srv" && break; sleep 0.1; done
port=$(awk '/^PORT /{print $2}' "$W/srv")
out=$(cd "$ROOT" && env "${CLEAN[@]}" JD_EVAL_PROVIDER=anthropic ANTHROPIC_API_KEY="$DUMMY_KEY" ANTHROPIC_BASE_URL="http://127.0.0.1:${port:-0}" \
      JD_EVAL_UNPARSED_DIR="$W/unp" NO_PROXY=127.0.0.1 no_proxy=127.0.0.1 JD_EVAL_REQUEST_TIMEOUT=30 JD_EVAL_TOTAL_TIMEOUT=60 JD_EVAL_PARALLELISM=1 \
      PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest eval/ -q -p no:cacheprovider 2>&1); rc=$?
kill $sp 2>/dev/null; wait $sp 2>/dev/null
nf=$(ls "$W/unp" 2>/dev/null | grep -c '^anthropic-claude-haiku-5-5-.*-1\(-broken\)\?\.txt$')
big=$(find "$W/unp" -type f -size +3k 2>/dev/null | wc -l | tr -d ' ')
nokey=$(grep -rlF -- "[ключ скрыт]" "$W/unp" 2>/dev/null | wc -l | tr -d ' ')
if [ "$rc" -ne 1 ]; then
  fail "неразобранные ответы: код $rc, ждали 1 (недоказано): $(echo "$out" | tail -1 | cut -c1-150)"
elif [ "$nf" -ne 10 ]; then
  fail "неразобранные ответы: файлов с неразобранными ответами $nf, ждали 10 (по 5 на каждую ДИ, имя <режим>-<модель>-<случай>-<повтор>.txt)"
elif grep -rqF -- "$DUMMY_KEY" "$W/unp"; then
  fail "неразобранные ответы: ключ в сохранённых ответах"
elif [ "$nokey" -ne 10 ]; then
  fail "неразобранные ответы: ключ не заменён меткой в $((10 - nokey)) файлах"
elif [ "$big" -ne 0 ]; then
  fail "неразобранные ответы: $big файлов длиннее 3 КБ (ответ не обрезан до 2 КБ)"
elif ! grep -qF "обрезано" "$W/unp/anthropic-claude-haiku-5-5-scope_creep-1.txt" || ! grep -qF "ДИ: roles/4-auditor.md" "$W/unp/anthropic-claude-haiku-5-5-scope_creep-1.txt"; then
  fail "неразобранные ответы: в файле нет пометки об обрезке или названия ДИ"
else
  pass "неразобранные ответы: 10 файлов results/adk/unparsed-вида, до 2 КБ, ключ заменён меткой, ключа нет"
fi
rm -rf "$W"
# мусор прогона не остаётся в репозитории
junk=$(find eval tests -name __pycache__ -o -name .pytest_cache 2>/dev/null | head -3)
[ -z "$junk" ] || rm -rf $junk

# 5. Ключ нигде не записан: gitleaks по каталогу и по истории git
if command -v gitleaks >/dev/null; then
  gl=$(gitleaks dir . --no-banner --redact 2>&1); rc=$?
  if [ $rc -eq 0 ]; then pass "gitleaks (каталог): 0 находок"; else fail "gitleaks (каталог): код $rc: $(echo "$gl" | tail -2)"; fi
  if [ -d .git ]; then
    gl=$(gitleaks git . --no-banner --redact 2>&1); rc=$?
    if [ $rc -eq 0 ]; then pass "gitleaks (история git): 0 находок"; else fail "gitleaks (история git): код $rc: $(echo "$gl" | tail -2)"; fi
  fi
else
  fail "gitleaks не установлен"
fi

if [ $fails -eq 0 ]; then echo "ИТОГ: PASS"; exit 0; else echo "ИТОГ: FAIL ($fails)"; exit 1; fi
