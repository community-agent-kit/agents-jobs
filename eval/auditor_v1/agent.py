"""Агент-аудитор с ранней ДИ (eval/versions/4-auditor.807b778.md) для сравнения в `adk web`."""

from __future__ import annotations

from auditor_agent.agent import REPO_ROOT
from auditor_agent.agent import build_agent

V1_ROLE = REPO_ROOT / "eval" / "versions" / "4-auditor.807b778.md"

try:
  root_agent = build_agent(role_file=V1_ROLE, name="auditor_v1")
except ValueError:  # неверный JD_EVAL_PROVIDER: conftest.py сообщит об этом понятно
  root_agent = None
