"""Агент-аудитор на ADK с испорченной ДИ (eval/broken/4-auditor.md)."""

from . import agent  # noqa: F401  — ADK ищет `agent.root_agent`

from auditor_agent import _register_custom_metrics

_register_custom_metrics()
