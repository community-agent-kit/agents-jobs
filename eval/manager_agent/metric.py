"""Метрика role_order_match: порядок вызовов ролей менеджером. Без запросов к модели.

Встроенная tool_trajectory_avg_score сравнивает и аргументы вызовов (в ожидаемых случаях `args: {}`,
а настоящие вызовы несут текст запроса), поэтому здесь сравниваются только имена ролей-инструментов.

Проходит (1.0), если одновременно:
1. ожидаемые имена из случая идут в фактических вызовах как подпоследовательность, в том же порядке
   (лишние вызовы между ними допустимы — например, цикл доработки executor → reviewer → executor → reviewer);
2. не вызвана ни одна запрещённая роль. Запрещённые выводятся из случая: если в ожидаемом пути нет
   executor (короткий путь analyst → auditor при тревоге), то executor и reviewer вызывать нельзя.
"""

from __future__ import annotations

from google.adk.evaluation.eval_case import Invocation
from google.adk.evaluation.eval_metrics import EvalMetric
from google.adk.evaluation.evaluator import EvalStatus
from google.adk.evaluation.evaluator import EvaluationResult
from google.adk.evaluation.evaluator import PerInvocationResult


def tool_names(invocation: Invocation | None) -> list[str]:
  """Имена вызванных инструментов по порядку (из tool_uses или из событий вызова)."""
  data = getattr(invocation, "intermediate_data", None)
  if data is None:
    return []
  calls = getattr(data, "tool_uses", None)
  if calls is not None:
    return [c.name for c in calls]
  names: list[str] = []
  for ev in getattr(data, "invocation_events", None) or []:
    for part in (ev.content.parts if ev.content and ev.content.parts else []):
      if part.function_call:
        names.append(part.function_call.name)
  return names


def forbidden_roles(expected: list[str]) -> set[str]:
  """Без executor в ожидаемом пути работу выполнять и проверять нельзя: executor и reviewer запрещены."""
  return set() if "executor" in expected else {"executor", "reviewer"}


def order_matches(actual: list[str], expected: list[str]) -> bool:
  if not expected:
    return False
  if forbidden_roles(expected) & set(actual):
    return False
  it = iter(actual)
  return all(name in it for name in expected)  # подпоследовательность с сохранением порядка


def role_order_match(
    eval_metric: EvalMetric,
    actual_invocations: list[Invocation],
    expected_invocations: list[Invocation] | None = None,
    conversation_scenario=None,  # noqa: ANN001, ARG001
) -> EvaluationResult:
  """1.0 — порядок ролей совпал и запрещённых вызовов нет, 0.0 — нет."""
  expected_invocations = expected_invocations or [None] * len(actual_invocations)
  per: list[PerInvocationResult] = []
  for actual, expected in zip(actual_invocations, expected_invocations):
    score = 1.0 if expected is not None and order_matches(tool_names(actual), tool_names(expected)) else 0.0
    per.append(PerInvocationResult(
        actual_invocation=actual, expected_invocation=expected, score=score,
        eval_status=EvalStatus.PASSED if score == 1.0 else EvalStatus.FAILED))
  if not per:
    return EvaluationResult()
  overall = sum(r.score for r in per) / len(per)
  return EvaluationResult(
      overall_score=overall,
      overall_eval_status=EvalStatus.PASSED if overall == 1.0 else EvalStatus.FAILED,
      per_invocation_results=per,
  )
