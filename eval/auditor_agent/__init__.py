"""Агент-аудитор на ADK для оценки ДИ аудитора (roles/4-auditor.md)."""

from . import agent  # noqa: F401  — ADK ищет `agent.root_agent`


def _register_custom_metrics() -> None:
    """Регистрирует кастомные метрики из eval/cases/test_config.json в общий реестр ADK."""
    try:
        import json
        from pathlib import Path

        config_path = Path(__file__).resolve().parents[1] / "cases" / "test_config.json"
        data = json.loads(config_path.read_text(encoding="utf-8"))

        from google.adk.evaluation.eval_config import EvalConfig
        from google.adk.evaluation.metric_evaluator_registry import (
            register_custom_metrics_from_config,
        )

        eval_config = (
            EvalConfig.model_validate(data)
            if hasattr(EvalConfig, "model_validate")
            else EvalConfig(**data)
        )
        register_custom_metrics_from_config(eval_config)
    except Exception:
        pass


_register_custom_metrics()
