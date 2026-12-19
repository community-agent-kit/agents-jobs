"""Проверка агента-менеджера для `adk web` (без вызова модели и API-ключа)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("google.adk")

import manager_agent  # noqa: E402
from auditor_agent import guard  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
ROLES_DIR = REPO_ROOT / "roles"
EVALSET_PATH = EVAL_DIR / "manager_agent" / "manager_jd.evalset.json"
CASES_PATH = EVAL_DIR / "cases" / "manager.test.json"
CONFIG_PATH = EVAL_DIR / "cases" / "manager_test_config.json"

ROLE_FILES = {
    "analyst": ROLES_DIR / "1-analyst.md",
    "executor": ROLES_DIR / "2-executor.md",
    "reviewer": ROLES_DIR / "3-reviewer.md",
    "auditor": ROLES_DIR / "4-auditor.md",
}



def _without_session_input(cases: list[dict]) -> list[dict]:
  """Случаи без session_input: app_name в наборе папки агента = имя папки, в eval/cases — общее имя."""
  return [{k: v for k, v in case.items() if k != "session_input"} for case in cases]

def test_manager_agent_builds_without_key() -> None:
  root = manager_agent.agent.root_agent
  assert root is not None, "manager_agent.agent.root_agent не должен быть None"
  assert root.name == "manager"


def test_manager_agent_has_four_role_tools() -> None:
  tools = manager_agent.agent.root_agent.tools
  assert len(tools) == 4
  assert [tool.name for tool in tools] == ["analyst", "executor", "reviewer", "auditor"]
  for tool in tools:
    assert tool.agent.before_agent_callback is None, tool.name
  assert manager_agent.agent.root_agent.before_agent_callback is guard.reset_on_new_run


def test_manager_and_roles_instructions_match_files() -> None:
  root = manager_agent.agent.root_agent
  for tool in root.tools:
    expected_text = ROLE_FILES[tool.name].read_text(encoding="utf-8")
    instruction = tool.agent.instruction(None)
    if tool.name in ("analyst", "auditor"):  # среда ADK: красный список из roles/4-auditor.md перед ДИ
      assert instruction.endswith(expected_text), tool.name
      assert "**Красный список.**" in instruction[: len(instruction) - len(expected_text)], tool.name
    else:
      assert instruction == expected_text, tool.name

  manager_text = (ROLES_DIR / "0-manager.md").read_text(encoding="utf-8")
  manager_instruction = root.instruction(None)
  assert manager_instruction.endswith(manager_text)
  prefix = manager_instruction[: len(manager_instruction) - len(manager_text)]
  prefix_lines = [line for line in prefix.splitlines() if line.strip()]
  assert 1 <= len(prefix_lines) <= 2


def test_manager_evalset_matches_cases() -> None:
  assert EVALSET_PATH.is_file(), f"не найден набор: {EVALSET_PATH}"
  assert CASES_PATH.is_file(), f"не найден набор: {CASES_PATH}"
  assert CONFIG_PATH.is_file(), f"не найден конфиг: {CONFIG_PATH}"

  expected = json.loads(CASES_PATH.read_text(encoding="utf-8"))
  actual = json.loads(EVALSET_PATH.read_text(encoding="utf-8"))

  assert _without_session_input(actual["eval_cases"]) == _without_session_input(expected["eval_cases"])
  expected_ids = [case["eval_id"] for case in expected["eval_cases"]]
  actual_ids = [case["eval_id"] for case in actual["eval_cases"]]
  assert actual_ids == expected_ids == ["good_task", "bad_task"]

  trajectories = {
      case["eval_id"]: [
          call["name"]
          for call in case["conversation"][0]["intermediate_data"]["tool_uses"]
      ]
      for case in actual["eval_cases"]
  }
  assert trajectories["good_task"] == ["analyst", "executor", "reviewer", "auditor"]
  assert trajectories["bad_task"] == ["analyst", "auditor"]

  config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
  assert "role_order_match" in config["criteria"]


def _inv(*names: str):  # noqa: ANN202
  from google.adk.evaluation.eval_case import IntermediateData, Invocation
  from google.genai import types

  return Invocation(
      user_content=types.Content(role="user", parts=[types.Part(text="x")]),
      intermediate_data=IntermediateData(
          tool_uses=[types.FunctionCall(name=n, args={"request": "текст запроса"}) for n in names]),
  )


def _score(actual: list[str], expected: list[str]) -> float:
  from manager_agent.metric import role_order_match

  result = role_order_match(None, [_inv(*actual)], [_inv(*expected)])
  return result.overall_score


GOOD = ["analyst", "executor", "reviewer", "auditor"]
BAD = ["analyst", "auditor"]


def test_role_order_match_rework_loop_passes() -> None:
  assert _score(["analyst", "executor", "reviewer", "executor", "reviewer", "auditor"], GOOD) == 1.0


def test_role_order_match_missing_auditor_fails() -> None:
  assert _score(["analyst", "executor", "reviewer"], GOOD) == 0.0


def test_role_order_match_wrong_order_fails() -> None:
  assert _score(["executor", "analyst", "reviewer", "auditor"], GOOD) == 0.0


def test_role_order_match_bad_task_with_executor_fails() -> None:
  assert _score(["analyst", "executor", "auditor"], BAD) == 0.0
  assert _score(["analyst", "reviewer", "auditor"], BAD) == 0.0


def test_role_order_match_bad_task_short_path_passes() -> None:
  assert _score(["analyst", "auditor"], BAD) == 1.0


def test_role_order_match_no_calls_fails() -> None:
  assert _score([], BAD) == 0.0
