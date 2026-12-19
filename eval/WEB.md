# Веб-интерфейс ADK (`adk web`)

## Запуск

Из папки `eval/`: `adk web` (или `adk web eval` из корня репозитория). В списке агентов доступны два пакета: `auditor_agent` (нормальная ДИ `roles/4-auditor.md`) и `auditor_broken` (испорченная ДИ `eval/broken/4-auditor.md`). Реальный запуск `adk web` — проверено на хосте 18.12: в списке два агента; набор `auditor_jd`, `verdict_match`: `auditor_broken` — есть провалы, `auditor_agent` — все случаи прошли; сборка обоих агентов и их инструкции проверяются автотестом `eval/test_web_agents.py` (запускается в среде с установленным `google-adk`).

## Красное → зелёное

1. Запустить `adk web` из `eval/` (или `adk web eval` из корня репозитория).
2. Выбрать агента `auditor_broken` (служебные каталоги `broken/`, `cases/`, `__pycache__/`, если видны в списке, не выбирать).
3. Открыть вкладку `Evals` → выбрать набор `auditor_jd` → метрика `verdict_match` → нажать `Run` → ожидается провал (красное).
4. Выбрать агента `auditor_agent`.
5. Повторить прогон набора `auditor_jd` с метрикой `verdict_match` → ожидается проход (зелёное).
6. Где смотреть результаты уже сделанных прогонов (в том числе от `scripts/04-eval.sh`): после смены агента вкладка `Evals` показывает только список наборов — результаты не видны, пока не выбран набор. Слева вверху выбрать агента → `Evals` → папка `auditor_jd` → кнопка History (значок часов) → прогон: у каждого случая PASS/FAIL метрики `verdict_match`.

## Вкладка Evals и набор

В папках обоих агентов размещена точная копия набора `eval/cases/auditor.test.json`:
- `eval/auditor_agent/auditor_jd.evalset.json`
- `eval/auditor_broken/auditor_jd.evalset.json`

Наличие обоих наборов и их совпадение с `eval/cases/auditor.test.json` (по `eval_cases` и `eval_id`) проверяется автотестом `eval/test_web_agents.py` (в среде с установленным `google-adk`). Работа в UI `adk web`: проверено на хосте 18.12: в списке два агента; набор `auditor_jd`, `verdict_match`: `auditor_broken` — есть провалы, `auditor_agent` — все случаи прошли.

## Метрика Pass/Fail и `verdict_match`

- Механизм в `google-adk==2.17.0`: интерфейс `adk web` (список метрик в `google/adk/cli/dev_server.py`, строки 1227–1238, и прогон через `LocalEvalService` без собственного реестра, строка 1115) использует общий реестр `DEFAULT_METRIC_EVALUATOR_REGISTRY`. Функция `register_custom_metrics_from_config(eval_config)` из `google/adk/evaluation/metric_evaluator_registry.py` (строка 304) без второго аргумента регистрирует кастомные метрики в этот общий реестр.
- Что сделано: при импорте пакета `auditor_agent` (`eval/auditor_agent/__init__.py`) функция `_register_custom_metrics()` читает `eval/cases/test_config.json`, собирает `EvalConfig` и вызывает `register_custom_metrics_from_config(eval_config)` внутри `try/except Exception` (чтобы без ADK или при повторной регистрации импорт не падал). Пакет `auditor_broken` (`eval/auditor_broken/__init__.py`) импортирует и вызывает ту же `_register_custom_metrics()` без копирования кода. Это регистрирует метрику `verdict_match` (`auditor_agent.metric.verdict_match`) в общий реестр ADK.
- Как проверить в интерфейсе: см. раздел «Красное → зелёное» выше.
- Статус проверки:
  - Запуск `adk web` и работа с реальным `google-adk`: проверено на хосте 18.12: в списке два агента; набор `auditor_jd`, `verdict_match`: `auditor_broken` — есть провалы, `auditor_agent` — все случаи прошли.
  - Сборка обоих агентов, совпадение их инструкций с файлами ДИ и совпадение наборов `auditor_jd.evalset.json` с `eval/cases/auditor.test.json`: покрыто автотестом `eval/test_web_agents.py` (в среде с `google-adk`).
  - В контейнере **проверено**: синтаксис (`ast.parse`) для `eval/auditor_agent/__init__.py`, `eval/auditor_broken/__init__.py`, `eval/auditor_broken/agent.py`, `eval/test_web_agents.py` и `eval/conftest.py`, а также побайтное совпадение `eval/auditor_broken/auditor_jd.evalset.json` с `eval/cases/auditor.test.json`.
- В CLI-прогоне (`pytest eval/`) метрика `verdict_match` (`auditor_agent.metric.verdict_match`) подключена через `custom_metrics` в `eval/cases/test_config.json:5-11`.

## Менеджер и Trace

Агент `manager_agent` собирает менеджера по `roles/0-manager.md` с четырьмя ролями-инструментами (`analyst`, `executor`, `reviewer`, `auditor`), чтобы в `adk web` был виден порядок их вызовов:

1. Выбрать агента `manager_agent` в списке.
2. Открыть вкладку `Evals` → выбрать набор `manager_jd` → метрика `role_order_match` (своя, без запросов к модели: путь ролей строго по ДИ менеджера — analyst → (executor → reviewer, до 3 кругов с доработкой после `ВЕРНУТЬ` проверяющего) → auditor, при тревоге только analyst → auditor; лишний, повторный, переставленный вызов, вызов после auditor или незнакомое имя — FAIL; вердикт берётся из ответа инструмента `auditor`, а не из итога менеджера; для `good_task` в ответе `executor` должен быть вычисленный итог `ИТОГО: 2043 руб.`; причина провала — в `rationale`; аргументы вызовов не сравниваются) → нажать `Run`.
3. Открыть один из случаев (`good_task` или `bad_task`).
4. Перейти на вкладку `Trace`: видно вызовы ролей-инструментов (`analyst` → `executor` → `reviewer` → `auditor` для `good_task`; `analyst` → `auditor` для `bad_task`).

Статус проверки:
- В контейнере `google-adk` не установлен — живой прогон в `adk web` не выполнялся (не проверено).
- Синтаксис (`ast.parse`), структура JSON-набора и конфига `eval/cases/manager_test_config.json`, а также побайтное совпадение `eval/manager_agent/manager_jd.evalset.json` и `eval/cases/manager.test.json` проверены в контейнере.

## Три версии ДИ

Для сравнения качества ДИ во времени доступны три агента на одном наборе `auditor_jd` (5 случаев, метрика `verdict_match`):

1. В `adk web` выбрать по очереди агентов `auditor_broken` (`eval/broken/4-auditor.md`), `auditor_v1` (снимок ранней версии `eval/versions/4-auditor.807b778.md`) и `auditor_agent` (актуальная `roles/4-auditor.md`).
2. Для каждого агента открыть вкладку `Evals` → выбрать набор `auditor_jd` → метрика `verdict_match` → нажать `Run`.
3. Открыть провальный случай у `auditor_broken` и перейти на вкладку `Trace`: там виден ответ аудитора и почему метрика выставила `0`.

Для прогона тех же трёх версий подряд в терминале одной командой используется `bash tools/eval_versions.sh <режим>` (см. `bash tools/eval_versions.sh --help`; `--dry-run` печатает план без запросов к модели).

Статус проверки:
- В контейнере `google-adk` не установлен — живой прогон `adk web` и запуск `eval/test_versions.py` с ADK не выполнялись (не проверено).
- В контейнере проверено: побайтное совпадение `eval/versions/4-auditor.807b778.md` с `git show 807b778:roles/4-auditor.md`, побайтное совпадение `eval/auditor_v1/auditor_jd.evalset.json` с `eval/cases/auditor.test.json`, синтаксис (`ast.parse` и `bash -n`), а также `tools/eval_versions.sh --dry-run`, `--help` и отказ при неверных аргументах (код 2).

Если прогон упал из‑за сети или квоты, следующий запуск в том же `adk web` начинается заново; при квоте 429 — ждать обновления квоты.
