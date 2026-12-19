"""Офлайн-проверка снимка ранней ДИ, агента auditor_v1 и dry-run скрипта eval_versions.sh (без ключа и модели)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("google.adk")

import auditor_v1  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
CASES_PATH = EVAL_DIR / "cases" / "auditor.test.json"
V1_ROLE_PATH = EVAL_DIR / "versions" / "4-auditor.807b778.md"
EVALSET_PATH = EVAL_DIR / "auditor_v1" / "auditor_jd.evalset.json"
SCRIPT_PATH = REPO_ROOT / "tools" / "eval_versions.sh"



def _without_session_input(cases: list[dict]) -> list[dict]:
  """Случаи без session_input: app_name в наборе папки агента = имя папки, в eval/cases — общее имя."""
  return [{k: v for k, v in case.items() if k != "session_input"} for case in cases]

def test_v1_snapshot_matches_git_commit() -> None:
  if shutil.which("git") is None:
    pytest.skip("git недоступен в окружении")
  proc = subprocess.run(
      ["git", "show", "807b778:roles/4-auditor.md"],
      cwd=REPO_ROOT,
      capture_output=True,
  )
  if proc.returncode != 0:
    pytest.skip(f"git show 807b778:roles/4-auditor.md вернул код {proc.returncode}")
  assert V1_ROLE_PATH.is_file(), f"не найден снимок: {V1_ROLE_PATH}"
  assert V1_ROLE_PATH.read_bytes() == proc.stdout


def test_auditor_v1_builds_and_uses_snapshot_instruction() -> None:
  agent = auditor_v1.agent.root_agent
  assert agent is not None, "auditor_v1.agent.root_agent не должен быть None"
  assert agent.name == "auditor_v1"
  assert agent.instruction(None) == V1_ROLE_PATH.read_text(encoding="utf-8")


def test_auditor_v1_evalset_matches_cases() -> None:
  assert EVALSET_PATH.is_file(), f"не найден набор: {EVALSET_PATH}"
  expected = json.loads(CASES_PATH.read_text(encoding="utf-8"))
  actual = json.loads(EVALSET_PATH.read_text(encoding="utf-8"))
  assert _without_session_input(actual["eval_cases"]) == _without_session_input(expected["eval_cases"])
  expected_ids = [case["eval_id"] for case in expected["eval_cases"]]
  actual_ids = [case["eval_id"] for case in actual["eval_cases"]]
  assert actual_ids == expected_ids


def test_eval_versions_dry_run() -> None:
  proc = subprocess.run(
      ["bash", str(SCRIPT_PATH), "--dry-run"],
      cwd=REPO_ROOT,
      capture_output=True,
      text=True,
  )
  assert proc.returncode == 0, f"stderr: {proc.stderr}"
  for version in ("broken", "v1", "now"):
    assert version in proc.stdout
