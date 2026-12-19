"""Агент-аудитор на ADK с ранней версией ДИ (eval/versions/4-auditor.807b778.md)."""

from . import agent  # noqa: F401  — ADK ищет `agent.root_agent`

from auditor_agent import _register_custom_metrics

_register_custom_metrics()
