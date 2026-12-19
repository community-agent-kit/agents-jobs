"""Запуск оценки одной ДИ аудитора через evaluate_role (для tools/eval_versions.sh)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from auditor_agent.runner import evaluate_role


@pytest.mark.asyncio
async def test_version_eval() -> None:
  raw_role = os.environ.get("JD_EVAL_ROLE_FILE", "").strip()
  if not raw_role:
    pytest.fail("не задана переменная окружения JD_EVAL_ROLE_FILE")
  role_file = Path(raw_role)
  if not role_file.is_file():
    pytest.fail(f"не найден файл ДИ: {role_file}")
  await evaluate_role(role_file)
