"""Агент-менеджер на ADK с четырьмя ролями-инструментами (roles/0-manager.md)."""

from . import agent  # noqa: F401


def _register_custom_metrics() -> None:
    """Регистрирует role_order_match из eval/cases/manager_test_config.json в общий реестр ADK."""
    import warnings

    try:
        import json
        from pathlib import Path

        config_path = Path(__file__).resolve().parents[1] / "cases" / "manager_test_config.json"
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
    except Exception as exc:
        warnings.warn(f"role_order_match не зарегистрирована: {exc!r}")


_register_custom_metrics()
