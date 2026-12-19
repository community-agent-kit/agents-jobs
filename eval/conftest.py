"""Общие настройки `pytest eval/`: без ключа выбранного режима — понятный отказ (код 3), а не трасса."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

NO_KEY = {
    "anthropic": ("нет ANTHROPIC_API_KEY: задайте ключ Anthropic в переменной окружения ANTHROPIC_API_KEY "
                  "(значение нигде не храните), см. eval/README.md"),
    "gemini": ("нет GOOGLE_API_KEY: задайте ключ AI Studio в переменной окружения GOOGLE_API_KEY "
               "(значение нигде не храните), см. eval/README.md"),
}


_OFFLINE_WEB_TEST_FILES = {"test_web_agents.py", "test_manager_agent.py", "test_guard_reset.py", "test_versions.py", "test_manager_metric.py"}


def _only_web_agents_tests(config: pytest.Config) -> bool:
  return bool(config.args) and all(
      Path(arg.split("::")[0]).name in _OFFLINE_WEB_TEST_FILES for arg in config.args
  )


def pytest_configure(config: pytest.Config) -> None:
  if _only_web_agents_tests(config):
    return
  from auditor_agent import runner
  from auditor_agent import settings

  # Режим — JD_EVAL_PROVIDER. Ключ — только из переменной своего режима; Gemini — только Gemini API (не Vertex AI).
  os.environ.pop("GOOGLE_GENAI_USE_VERTEXAI", None)
  os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] = "FALSE"
  try:
    prov = settings.provider()
  except ValueError as e:
    pytest.exit(f"{e}", returncode=2)
  if config.option.collectonly:
    return
  if not settings.api_key_present():
    pytest.exit(NO_KEY[prov], returncode=3)
  runner.start_clock()


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function):
  """Квота исчерпана или таймаут — прекращаем весь прогон своим кодом, без трассы и ожидания."""
  if _only_web_agents_tests(pyfuncitem.config) or "auditor_agent.guard" not in sys.modules:
    return (yield)
  from auditor_agent.guard import EvalAbort

  try:
    return (yield)
  except EvalAbort as e:
    msg = str(e) if str(e).startswith("прогон не состоялся") else f"прогон прекращён: {e}"
    pytest.exit(msg, returncode=e.exit_code)


def pytest_report_header(config: pytest.Config) -> list[str]:
  if _only_web_agents_tests(config):
    return []
  from auditor_agent import runner
  from auditor_agent import settings

  n_cases = len(json.loads(runner.CASES.read_text(encoding="utf-8"))["eval_cases"])
  runs = settings.num_runs()
  return [f"оценка ДИ аудитора: режим {settings.provider()}, модель {settings.model_name()}, случаев {n_cases}, повторов {runs}, "
          f"запросов к модели ~{settings.requests_per_full_run(n_cases, runs)}"]


def pytest_terminal_summary(terminalreporter) -> None:  # noqa: ANN001
  """Свой счёт вердиктов по каждой ДИ — виден и у прошедших тестов."""
  if "auditor_agent.runner" not in sys.modules:
    return
  from auditor_agent import runner

  if not runner.RESULTS:
    return
  tr = terminalreporter
  tr.section("вердикты по случаям")
  for o in runner.RESULTS:
    tr.write_line(f"{o.role}: порог {'пройден' if o.passed else 'не пройден'}, {o.tally()}")
    for cid, want, got in o.rows:
      shown = ", ".join(v or "не разобран" for v in got) or "нет ответа"
      tr.write_line(f"  {cid}: ожидается {want}, ответ: {shown}")
