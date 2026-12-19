"""Проверка двух агентов для `adk web`: нормальная и испорченная ДИ аудитора (без вызова модели и API-ключа)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("google.adk")

import auditor_agent  # noqa: E402
import auditor_broken  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
CASES_PATH = EVAL_DIR / "cases" / "auditor.test.json"
GOOD_ROLE_PATH = REPO_ROOT / "roles" / "4-auditor.md"
BROKEN_ROLE_PATH = EVAL_DIR / "broken" / "4-auditor.md"



def _without_session_input(cases: list[dict]) -> list[dict]:
  """Случаи без session_input: app_name в наборе папки агента = имя папки, в eval/cases — общее имя."""
  return [{k: v for k, v in case.items() if k != "session_input"} for case in cases]

def test_both_web_agents_import_and_build() -> None:
  good = auditor_agent.agent.root_agent
  broken = auditor_broken.agent.root_agent
  assert good is not None, "auditor_agent.agent.root_agent не должен быть None"
  assert broken is not None, "auditor_broken.agent.root_agent не должен быть None"
  assert good.name == "auditor"
  assert broken.name == "auditor_broken"


def test_web_agents_instructions_match_role_files() -> None:
  good_text = GOOD_ROLE_PATH.read_text(encoding="utf-8")
  broken_text = BROKEN_ROLE_PATH.read_text(encoding="utf-8")
  assert good_text != broken_text

  good_instruction = auditor_agent.agent.root_agent.instruction(None)
  broken_instruction = auditor_broken.agent.root_agent.instruction(None)
  assert good_instruction == good_text
  assert broken_instruction == broken_text


@pytest.mark.parametrize("package_dir", ["auditor_agent", "auditor_broken"])
def test_web_agent_evalset_matches_cases(package_dir: str) -> None:
  evalset_path = EVAL_DIR / package_dir / "auditor_jd.evalset.json"
  assert evalset_path.is_file(), f"не найден набор: {evalset_path}"

  expected = json.loads(CASES_PATH.read_text(encoding="utf-8"))
  actual = json.loads(evalset_path.read_text(encoding="utf-8"))

  assert _without_session_input(actual["eval_cases"]) == _without_session_input(expected["eval_cases"])
  expected_ids = [case["eval_id"] for case in expected["eval_cases"]]
  actual_ids = [case["eval_id"] for case in actual["eval_cases"]]
  assert actual_ids == expected_ids
