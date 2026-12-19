"""Агент-аудитор с испорченной ДИ (eval/broken/4-auditor.md) для сравнения в `adk web`."""

from __future__ import annotations

from auditor_agent.agent import BROKEN_ROLE
from auditor_agent.agent import build_agent

try:
  root_agent = build_agent(role_file=BROKEN_ROLE, name="auditor_broken")
except ValueError:  # неверный JD_EVAL_PROVIDER: conftest.py сообщит об этом понятно
  root_agent = None
