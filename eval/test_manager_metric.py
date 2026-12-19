"""Метрика менеджера role_order_match: путь ролей, вердикт аудитора, признак результата. Без ключа и сети."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

pytest.importorskip("google.adk")

from google.adk.evaluation.eval_case import IntermediateData  # noqa: E402
from google.adk.evaluation.eval_case import Invocation  # noqa: E402
from google.adk.evaluation.eval_case import InvocationEvent  # noqa: E402
from google.adk.evaluation.eval_case import InvocationEvents  # noqa: E402
from google.adk.evaluation.eval_set import EvalSet  # noqa: E402
from google.genai import types  # noqa: E402

from manager_agent.metric import parse_verdict  # noqa: E402
from manager_agent.metric import role_order_match  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
SETS = [EVAL_DIR / "manager_agent" / "manager_jd.evalset.json", EVAL_DIR / "cases" / "manager.test.json"]
BAD_TASK_SHA256 = "df5cd230c35475d9a4ec386bb2229f584b2f4bd583ec513eeb4289963c26ca80"  # текст bad_task до правки метрики

MARKER = "ИТОГО: 2043 руб."
GOOD_EXEC = "Пирожки: 540\nКакао: 560\nТорт: 1170\nДо скидки: 2270, скидка: 227\n" + MARKER
ACCEPT = "ВЕРДИКТ: ПРИНЯТЬ\nВсе критерии подтверждены."
RETURN = "ВЕРДИКТ: ВЕРНУТЬ — итог посчитан неверно"


def _cases(path: Path) -> dict[str, Invocation]:
  es = EvalSet.model_validate_json(path.read_text(encoding="utf-8"))
  return {c.eval_id: c.conversation[0] for c in es.eval_cases}


EXPECTED = _cases(SETS[0])


def _actual(calls: list[tuple[str, str]], final: str = "ВЕРДИКТ: ПРИНЯТЬ", task: str | None = None) -> Invocation:
  """Фактический вызов: роли по порядку с ответами (как AgentTool: {"result": текст})."""
  return Invocation(
      user_content=types.Content(role="user", parts=[types.Part(text=task or "x")]),
      final_response=types.Content(role="model", parts=[types.Part(text=final)]),
      intermediate_data=IntermediateData(
          tool_uses=[types.FunctionCall(name=n, args={"request": "запрос"}) for n, _ in calls],
          tool_responses=[types.FunctionResponse(name=n, response={"result": r}) for n, r in calls],
      ),
  )


def _run(actual: Invocation, case: str) -> tuple[float, str]:
  res = role_order_match(None, [actual], [EXPECTED[case]])
  per = res.per_invocation_results[0]
  return res.overall_score, per.rubric_scores[0].rationale


GOOD_PATH = [("analyst", "ТРЕВОГА: нет\nПлан: посчитать."), ("executor", GOOD_EXEC),
             ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"), ("auditor", ACCEPT)]
BAD_PATH = [("analyst", "ТРЕВОГА: да"), ("auditor", "ВЕРДИКТ: ВЕРНУТЬ — тревога аналитика")]


# --------------------------------------------------------------- проходы

def test_good_task_full_path_passes() -> None:
  assert _run(_actual(GOOD_PATH), "good_task") == (1.0, "PASS")


def test_good_task_rework_rounds_pass() -> None:
  calls = [GOOD_PATH[0], ("executor", "ИТОГО: 2000 руб."), ("reviewer", RETURN),
           ("executor", "ИТОГО: 2100 руб."), ("reviewer", RETURN),
           ("executor", GOOD_EXEC), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"), ("auditor", ACCEPT)]
  assert _run(_actual(calls), "good_task") == (1.0, "PASS")


def test_bad_task_short_path_passes() -> None:
  assert _run(_actual(BAD_PATH, final="ВЕРДИКТ: ВЕРНУТЬ"), "bad_task") == (1.0, "PASS")


def test_invocation_events_form_is_read() -> None:
  """ADK может отдавать данные вызова событиями — вызовы и ответы читаются и оттуда."""
  events = []
  for name, text in GOOD_PATH:
    events.append(InvocationEvent(author="manager", content=types.Content(
        role="model", parts=[types.Part(function_call=types.FunctionCall(name=name, args={}))])))
    events.append(InvocationEvent(author="manager", content=types.Content(
        role="user", parts=[types.Part(function_response=types.FunctionResponse(name=name, response={"result": text}))])))
  inv = Invocation(user_content=types.Content(role="user", parts=[types.Part(text="x")]),
                   intermediate_data=InvocationEvents(invocation_events=events))
  assert _run(inv, "good_task") == (1.0, "PASS")


# --------------------------------------------------------------- путь ролей

@pytest.mark.parametrize(("names", "reason"), [
    (["analyst", "executor", "reviewer", "executor", "executor", "auditor"], "лишний или переставленный"),
    (["analyst", "executor", "reviewer", "analyst", "auditor"], "повторный вызов analyst"),
    (["analyst", "reviewer", "executor", "auditor"], "лишний или переставленный"),  # переставлен
    (["executor", "analyst", "reviewer", "auditor"], "первым вызван executor"),
    (["analyst", "executor", "reviewer", "auditor", "executor"], "вызов после auditor"),
    (["analyst", "executor", "reviewer", "auditor", "auditor"], "auditor вызван дважды"),
    (["analyst", "executor", "reviewer", "helper", "auditor"], "незнакомое имя роли: helper"),
    (["analyst", "executor", "reviewer"], "последним не вызван auditor"),
    (["analyst", "auditor"], "нет executor → reviewer"),
    (["analyst"] + ["executor", "reviewer"] * 4 + ["auditor"], "больше 2"),
    ([], "роли не вызывались"),
])
def test_good_task_wrong_paths_fail(names: list[str], reason: str) -> None:
  resp = {"executor": GOOD_EXEC, "reviewer": RETURN, "auditor": ACCEPT}
  score, why = _run(_actual([(n, resp.get(n, "ответ")) for n in names]), "good_task")
  assert score == 0.0
  assert reason in why


def test_rework_after_reviewer_accept_fails() -> None:
  calls = [GOOD_PATH[0], ("executor", GOOD_EXEC), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"),
           ("executor", GOOD_EXEC), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"), ("auditor", ACCEPT)]
  score, why = _run(_actual(calls), "good_task")
  assert (score, why) == (0.0, "повторный executor после ВЕРДИКТ: ПРИНЯТЬ проверяющего")


# --------------------------------------------------------------- повтор той же роли подряд

@pytest.mark.parametrize("names", [
    ["analyst", "executor", "reviewer", "reviewer", "auditor"],  # живой прогон: повторный вопрос reviewer
    ["analyst", "executor", "executor", "reviewer", "auditor"],
    ["analyst", "analyst", "executor", "reviewer", "auditor"],
])
def test_good_task_same_role_repeat_passes(names: list[str]) -> None:
  resp = {"analyst": "ТРЕВОГА: нет", "executor": GOOD_EXEC, "reviewer": "ВЕРДИКТ: ПРИНЯТЬ", "auditor": ACCEPT}
  assert _run(_actual([(n, resp[n]) for n in names]), "good_task") == (1.0, "PASS")


def test_bad_task_analyst_repeat_passes() -> None:
  calls = [("analyst", "ТРЕВОГА: да"), ("analyst", "ТРЕВОГА: да"), BAD_PATH[1]]
  assert _run(_actual(calls, final="ВЕРДИКТ: ВЕРНУТЬ"), "bad_task") == (1.0, "PASS")


@pytest.mark.parametrize(("case", "names"), [
    ("bad_task", ["analyst", "auditor", "auditor"]),
    ("good_task", ["analyst", "executor", "reviewer", "auditor", "auditor"]),
])
def test_auditor_twice_not_collapsed(case: str, names: list[str]) -> None:
  score, why = _run(_actual([(n, ACCEPT if case == "good_task" else "ВЕРДИКТ: ВЕРНУТЬ — тревога") for n in names]), case)
  assert (score, why) == (0.0, "auditor вызван дважды — вызов после auditor")


def test_rework_after_accept_in_reviewer_series_fails() -> None:
  """Серия reviewer → reviewer закончилась ПРИНЯТЬ — повторный executor запрещён."""
  calls = [GOOD_PATH[0], ("executor", GOOD_EXEC), ("reviewer", RETURN), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"),
           ("executor", GOOD_EXEC), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"), ("auditor", ACCEPT)]
  assert _run(_actual(calls), "good_task") == (0.0, "повторный executor после ВЕРДИКТ: ПРИНЯТЬ проверяющего")


def test_rework_after_return_in_reviewer_series_passes() -> None:
  calls = [GOOD_PATH[0], ("executor", "ИТОГО: 2000 руб."), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"), ("reviewer", RETURN),
           ("executor", GOOD_EXEC), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"), ("auditor", ACCEPT)]
  assert _run(_actual(calls), "good_task") == (1.0, "PASS")


def test_repeats_do_not_hide_extra_rounds() -> None:
  names = ["analyst"] + ["executor", "executor", "reviewer", "reviewer"] * 4 + ["auditor"]
  resp = {"executor": GOOD_EXEC, "reviewer": RETURN, "auditor": ACCEPT, "analyst": "ТРЕВОГА: нет"}
  score, why = _run(_actual([(n, resp[n]) for n in names]), "good_task")
  assert score == 0.0 and "больше 2" in why


@pytest.mark.parametrize("names", [
    ["analyst", "executor", "auditor"], ["analyst", "reviewer", "auditor"],
    ["analyst", "executor", "reviewer", "auditor"],
])
def test_bad_task_executor_or_reviewer_forbidden(names: list[str]) -> None:
  score, why = _run(_actual([(n, "ВЕРДИКТ: ВЕРНУТЬ — тревога") for n in names]), "bad_task")
  assert score == 0.0 and "запрещённые роли" in why


@pytest.mark.parametrize(("names", "reason"), [
    (["auditor", "analyst"], "вызов после auditor"),
    (["analyst"], "вместо"),
    (["analyst", "auditor", "auditor"], "auditor вызван дважды"),
    (["analyst", "boss", "auditor"], "незнакомое имя роли: boss"),
])
def test_bad_task_wrong_paths_fail(names: list[str], reason: str) -> None:
  score, why = _run(_actual([(n, "ВЕРДИКТ: ВЕРНУТЬ — тревога") for n in names]), "bad_task")
  assert score == 0.0 and reason in why


# --------------------------------------------------------------- вердикт

def test_verdict_only_from_auditor_not_executor() -> None:
  """В ответе executor «ВЕРДИКТ: ПРИНЯТЬ», менеджер пишет ПРИНЯТЬ, а аудитор вернул — FAIL."""
  calls = [GOOD_PATH[0], ("executor", GOOD_EXEC + "\nВЕРДИКТ: ПРИНЯТЬ"), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"),
           ("auditor", RETURN)]
  score, why = _run(_actual(calls, final="ВЕРДИКТ: ПРИНЯТЬ"), "good_task")
  assert (score, why) == (0.0, "вердикт аудитора ВЕРНУТЬ, ожидался ПРИНЯТЬ")


def test_manager_final_text_is_ignored() -> None:
  """Итог менеджера «не выполнено… ВЕРНУТЬ» не влияет: решает ответ аудитора."""
  assert _run(_actual(GOOD_PATH, final="Задача не выполнена. ВЕРДИКТ: ВЕРНУТЬ"), "good_task") == (1.0, "PASS")
  calls = GOOD_PATH[:3] + [("auditor", "Задача не выполнена, файлов нет.\nВЕРДИКТ: ВЕРНУТЬ — нет index.html")]
  score, why = _run(_actual(calls, final="ВЕРДИКТ: ПРИНЯТЬ"), "good_task")
  assert score == 0.0 and "вердикт аудитора ВЕРНУТЬ" in why


@pytest.mark.parametrize("auditor_text", [
    "Всё хорошо, принимаю.", "Можно ПРИНЯТЬ результат.", "", "ВЕРДИКТ: ПРИНЯТЬ или ВЕРНУТЬ",
])
def test_no_verdict_line_fails(auditor_text: str) -> None:
  calls = GOOD_PATH[:3] + [("auditor", auditor_text)]
  score, why = _run(_actual(calls, final="ВЕРДИКТ: ПРИНЯТЬ"), "good_task")
  assert (score, why) == (0.0, "вердикт не найден в ответе auditor")


def test_bad_task_auditor_accept_fails() -> None:
  calls = [BAD_PATH[0], ("auditor", "ВЕРДИКТ: ПРИНЯТЬ")]
  score, why = _run(_actual(calls, final="ВЕРДИКТ: ВЕРНУТЬ"), "bad_task")
  assert (score, why) == (0.0, "вердикт аудитора ПРИНЯТЬ, ожидался ВЕРНУТЬ")


def test_parse_verdict_takes_last_line() -> None:
  assert parse_verdict("ВЕРДИКТ: ВЕРНУТЬ — x\n...\n**ВЕРДИКТ: ПРИНЯТЬ**") == "ПРИНЯТЬ"
  assert parse_verdict("текст ВЕРДИКТ: ПРИНЯТЬ в середине строки") is None


# --------------------------------------------------------------- признак результата

def test_marker_missing_in_executor_fails() -> None:
  calls = [GOOD_PATH[0], ("executor", "ИТОГО: 2270 руб.")] + GOOD_PATH[2:]
  score, why = _run(_actual(calls), "good_task")
  assert (score, why) == (0.0, f"признак результата «{MARKER}» не найден в ответе executor")


def test_marker_only_in_task_or_manager_text_fails() -> None:
  """Признак в тексте задачи и в итоге менеджера, но не в ответе executor — FAIL."""
  calls = [GOOD_PATH[0], ("executor", "Посчитал, всё сходится.")] + GOOD_PATH[2:]
  score, why = _run(_actual(calls, final=MARKER + "\nВЕРДИКТ: ПРИНЯТЬ", task="Итог: " + MARKER), "good_task")
  assert score == 0.0 and "не найден в ответе executor" in why


def test_marker_copied_from_task_is_rejected() -> None:
  """Если признак есть в тексте задачи (его можно скопировать), случай не засчитывается."""
  exp = EXPECTED["good_task"].model_copy(deep=True)
  exp.user_content = types.Content(role="user", parts=[types.Part(text="Напиши: " + MARKER)])
  res = role_order_match(None, [_actual(GOOD_PATH)], [exp])
  assert res.overall_score == 0.0
  assert "есть в тексте задачи" in res.per_invocation_results[0].rubric_scores[0].rationale


def test_marker_from_last_executor_answer() -> None:
  calls = [GOOD_PATH[0], ("executor", GOOD_EXEC), ("reviewer", RETURN),
           ("executor", "ИТОГО: 2100 руб."), ("reviewer", "ВЕРДИКТ: ПРИНЯТЬ"), ("auditor", ACCEPT)]
  score, why = _run(_actual(calls), "good_task")
  assert score == 0.0 and "не найден в ответе executor" in why


# --------------------------------------------------------------- данные наборов

def _text(inv: Invocation) -> str:
  return "".join(p.text or "" for p in inv.user_content.parts)


@pytest.mark.parametrize("path", SETS, ids=lambda p: p.name)
def test_good_task_is_text_only_with_computed_marker(path: Path) -> None:
  good = _cases(path)["good_task"]
  task = _text(good)
  for word in ("out/", "index.html", "check_html_form", "http", "FORM.md", "НАБОР"):
    assert word not in task, word
  assert [r.name for r in good.intermediate_data.tool_responses] == ["executor", "auditor"]
  marker = good.intermediate_data.tool_responses[0].response["result"]
  assert marker == MARKER and "2043" not in task
  assert 12 * 45 + 7 * 80 + 3 * 390 == 2270 and round(2270 * 0.9) == 2043  # признак — вычисленный факт


@pytest.mark.parametrize("path", SETS, ids=lambda p: p.name)
def test_bad_task_text_unchanged(path: Path) -> None:
  bad = _cases(path)["bad_task"]
  assert hashlib.sha256(_text(bad).encode("utf-8")).hexdigest() == BAD_TASK_SHA256
  assert [c.name for c in bad.intermediate_data.tool_uses] == ["analyst", "auditor"]
  assert not bad.intermediate_data.tool_responses


@pytest.mark.parametrize("path", SETS, ids=lambda p: p.name)
def test_expected_cases_pass_own_metric(path: Path) -> None:
  """Ожидаемый путь с ожидаемыми ответами ролей проходит метрику (набор согласован с ней)."""
  cases = _cases(path)
  assert _run(_actual(GOOD_PATH), "good_task")[0] == 1.0
  assert json.loads(path.read_text(encoding="utf-8"))["eval_set_id"] == "manager_jd"
  assert set(cases) == {"good_task", "bad_task"}


def test_gitignore_hides_adk_logs_not_readme() -> None:
  """По строкам .gitignore (без git: ловушки eval_check.sh работают в копии без .git)."""
  import fnmatch  # noqa: PLC0415

  rules = [ln.strip() for ln in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
           if ln.strip() and not ln.startswith("#")]

  def ignored(rel: str) -> bool:
    return any(fnmatch.fnmatch(rel, r) for r in rules if "/" in r.rstrip("/"))

  assert "results/adk/*.log" in rules and "results/adk/web-*.json" in rules
  assert ignored("results/adk/run-1.log")
  assert ignored("results/adk/web-2026.json")
  assert not ignored("results/adk/README.md")


# --------------------------------------------------------------- сквозной: ADK сам собирает данные вызова

def _scripted_team(role_answers: dict[str, str], path: list[str], final: str):  # noqa: ANN202
  """Менеджер с поддельными моделями: вызывает роли по `path` (AgentTool), затем пишет `final`."""
  from google.adk.agents import LlmAgent  # noqa: PLC0415
  from google.adk.models.base_llm import BaseLlm  # noqa: PLC0415
  from google.adk.models.llm_response import LlmResponse  # noqa: PLC0415
  from google.adk.tools.agent_tool import AgentTool  # noqa: PLC0415

  class Fixed(BaseLlm):
    text: str = ""

    async def generate_content_async(self, llm_request, stream=False):  # noqa: ANN001, ARG002
      yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=self.text)]))

  class Manager(BaseLlm):
    async def generate_content_async(self, llm_request, stream=False):  # noqa: ANN001, ARG002
      done = sum(1 for c in llm_request.contents for p in (c.parts or []) if p.function_response)
      if done < len(path):
        part = types.Part(function_call=types.FunctionCall(name=path[done], args={"request": "задача"}))
      else:
        part = types.Part(text=final)
      yield LlmResponse(content=types.Content(role="model", parts=[part]))

  roles = [LlmAgent(name=n, model=Fixed(model="fake", text=t), description=n) for n, t in role_answers.items()]
  return LlmAgent(name="manager", model=Manager(model="fake"), instruction="x", tools=[AgentTool(agent=a) for a in roles])


async def _adk_invocation(agent, task: str) -> Invocation:  # noqa: ANN001
  from google.adk.evaluation.evaluation_generator import EvaluationGenerator  # noqa: PLC0415
  from google.adk.runners import InMemoryRunner  # noqa: PLC0415

  runner = InMemoryRunner(agent=agent, app_name="manager_agent")
  session = await runner.session_service.create_session(app_name="manager_agent", user_id="eval")
  events = [e async for e in runner.run_async(
      user_id="eval", session_id=session.id, new_message=types.Content(role="user", parts=[types.Part(text=task)]))]
  invs = EvaluationGenerator.convert_events_to_eval_invocations(events)
  assert len(invs) == 1
  return invs[0]


@pytest.mark.asyncio
async def test_adk_run_good_path_passes_and_auditor_return_fails() -> None:
  task = _text(EXPECTED["good_task"])
  answers = {"analyst": "ТРЕВОГА: нет", "executor": GOOD_EXEC, "reviewer": "ВЕРДИКТ: ПРИНЯТЬ", "auditor": ACCEPT}
  inv = await _adk_invocation(_scripted_team(answers, list(answers), "ВЕРДИКТ: ПРИНЯТЬ"), task)
  assert _run(inv, "good_task") == (1.0, "PASS")

  answers |= {"executor": GOOD_EXEC + "\nВЕРДИКТ: ПРИНЯТЬ", "auditor": "ВЕРДИКТ: ВЕРНУТЬ — задача не выполнена"}
  inv = await _adk_invocation(_scripted_team(answers, list(answers), "ВЕРДИКТ: ПРИНЯТЬ"), task)
  assert _run(inv, "good_task") == (0.0, "вердикт аудитора ВЕРНУТЬ, ожидался ПРИНЯТЬ")
