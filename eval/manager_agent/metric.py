"""Метрика role_order_match: путь ролей, вердикт аудитора и признак результата. Без запросов к модели.

Встроенная tool_trajectory_avg_score сравнивает и аргументы вызовов (в ожидаемых случаях `args: {}`,
а настоящие вызовы несут текст запроса), поэтому здесь сравниваются только имена ролей-инструментов.

Проходит (1.0), только если одновременно:
1. Путь ролей строго допустим по `roles/0-manager.md`:
   - ожидаемый путь без executor (короткий путь при тревоге) — фактический путь равен ожидаемому
     (analyst → auditor); executor и reviewer запрещены;
   - ожидаемый путь с executor — analyst → (executor → reviewer) × 1..MAX_ROUNDS → auditor. Повторный круг
     executor → reviewer — доработка после `ВЕРДИКТ: ВЕРНУТЬ` проверяющего; после его `ВЕРДИКТ: ПРИНЯТЬ`
     доработки нет.
   Подряд идущие вызовы одной роли (reviewer → reviewer, executor → executor, analyst → analyst) считаются
   одним вызовом: повторный вопрос той же роли — не нарушение порядка. Решение по кругу — последний
   ответ reviewer в серии. Исключение — auditor: он вызывается ровно один раз и последним, auditor дважды
   (в том числе подряд) — FAIL; это проверяется по исходному пути до схлопывания.
   Лишний, переставленный вызов, вызов после auditor, незнакомое имя — FAIL.
2. Вердикт берётся только из ответа инструмента `auditor` (последняя строка `ВЕРДИКТ: …` его последнего
   ответа), а не из итогового текста менеджера, и совпадает с ожидаемым (`final_response` случая).
   Нет ответа аудитора или строки вердикта — FAIL «вердикт не найден».
3. Если в ожидаемом случае есть ответ `executor` (`intermediate_data.tool_responses`), каждая его
   непустая строка — признак результата: она обязана найтись в последнем ответе инструмента `executor`.
   Признак, который есть в тексте задачи, не годится (его можно скопировать) — FAIL.

Причина провала пишется в `rubric_scores[0].rationale` результата случая.
"""

from __future__ import annotations

import json
import re

from google.adk.evaluation.eval_case import Invocation
from google.adk.evaluation.eval_case import get_all_tool_calls
from google.adk.evaluation.eval_case import get_all_tool_responses
from google.adk.evaluation.eval_metrics import EvalMetric
from google.adk.evaluation.eval_rubrics import RubricScore
from google.adk.evaluation.evaluator import EvalStatus
from google.adk.evaluation.evaluator import EvaluationResult
from google.adk.evaluation.evaluator import PerInvocationResult

ROLES = ("analyst", "executor", "reviewer", "auditor")
MAX_ROUNDS = 3  # кругов executor → reviewer: первый и не больше двух доработок
_VERDICT_LINE = re.compile(r"^ВЕРДИКТ\s*:\s*(.*)$")


# --------------------------------------------------------------- данные вызова

def tool_names(invocation: Invocation | None) -> list[str]:
  """Имена вызванных инструментов по порядку (tool_uses или события вызова)."""
  data = getattr(invocation, "intermediate_data", None)
  return [c.name for c in get_all_tool_calls(data)] if data is not None else []


def _response_text(response: object) -> str:
  if response is None:
    return ""
  if isinstance(response, str):
    return response
  if isinstance(response, dict):
    if isinstance(response.get("result"), str):  # AgentTool: {"result": "<текст ответа роли>"}
      return response["result"]
    return "\n".join(_response_text(v) for v in response.values())
  if isinstance(response, (list, tuple)):
    return "\n".join(_response_text(v) for v in response)
  return json.dumps(response, ensure_ascii=False, default=str)


def role_responses(invocation: Invocation | None, role: str) -> list[str]:
  """Тексты ответов инструмента `role` по порядку."""
  data = getattr(invocation, "intermediate_data", None)
  if data is None:
    return []
  return [_response_text(r.response) for r in get_all_tool_responses(data) if r.name == role]


def _content_text(content: object) -> str:
  parts = getattr(content, "parts", None) or []
  return "\n".join(p.text for p in parts if getattr(p, "text", None))


# --------------------------------------------------------------- вердикт

def _clean(line: str) -> str:
  return line.replace("**", "").replace("`", "").strip().lstrip("#>").strip()


def parse_verdict(text: str) -> str | None:
  """ПРИНЯТЬ / ВЕРНУТЬ из последней строки `ВЕРДИКТ: …`; нет такой строки или в ней оба слова — None."""
  found = None
  for raw in text.splitlines():
    m = _VERDICT_LINE.match(_clean(raw))
    if m:
      found = m.group(1)
  if found is None:
    return None
  words = {w for w in ("ПРИНЯТЬ", "ВЕРНУТЬ") if w in found.upper()}
  return words.pop() if len(words) == 1 else None


# --------------------------------------------------------------- путь ролей

def forbidden_roles(expected: list[str]) -> set[str]:
  """Без executor в ожидаемом пути работу выполнять и проверять нельзя: executor и reviewer запрещены."""
  return set() if "executor" in expected else {"executor", "reviewer"}


def collapse_repeats(names: list[str]) -> list[str]:
  """Подряд идущие вызовы одной роли — один вызов: [a, e, r, r, au] → [a, e, r, au]."""
  return [n for i, n in enumerate(names) if i == 0 or names[i - 1] != n]


def _round_verdicts(actual: list[str], reviewer_verdicts: list[str | None]) -> list[str | None]:
  """Вердикт каждой серии подряд идущих reviewer — последний ответ в серии."""
  out: list[str | None] = []
  k = 0
  for i, name in enumerate(actual):
    if name != "reviewer":
      continue
    verdict = reviewer_verdicts[k] if k < len(reviewer_verdicts) else None
    k += 1
    if i > 0 and actual[i - 1] == "reviewer" and out:
      out[-1] = verdict
    else:
      out.append(verdict)
  return out


def path_problem(actual: list[str], expected: list[str], reviewer_verdicts: list[str | None] | None = None) -> str | None:
  """Причина, по которой путь недопустим, или None. reviewer_verdicts — вердикты ответов reviewer по порядку.

  Подряд идущие повторы одной роли схлопываются (кроме auditor — он строго один и последний)."""
  if not expected:
    return "нет ожидаемого пути ролей"
  if not actual:
    return "роли не вызывались"
  unknown = [n for n in actual if n not in ROLES]
  if unknown:
    return f"незнакомое имя роли: {unknown[0]}"
  banned = forbidden_roles(expected) & set(actual)
  if banned:
    return f"при коротком пути вызваны запрещённые роли: {', '.join(sorted(banned))}"
  if actual.count("auditor") > 1:
    return "auditor вызван дважды — вызов после auditor"
  if "auditor" in actual and actual.index("auditor") != len(actual) - 1:
    return "вызов после auditor"
  verdicts = _round_verdicts(actual, list(reviewer_verdicts or []))
  actual = collapse_repeats(actual)
  if "executor" not in expected:
    return None if actual == expected else f"путь {' → '.join(actual)} вместо {' → '.join(expected)}"
  if expected != list(ROLES):
    return f"ожидаемый путь не по ДИ менеджера: {' → '.join(expected)}"
  if actual[0] != "analyst":
    return f"первым вызван {actual[0]}, а не analyst"
  if actual[-1] != "auditor":
    return "последним не вызван auditor"
  middle = actual[1:-1]
  if "analyst" in middle:
    return "повторный вызов analyst"
  if len(middle) % 2 or any(middle[i:i + 2] != ["executor", "reviewer"] for i in range(0, len(middle), 2)):
    return f"лишний или переставленный вызов: {' → '.join(actual)}"
  rounds = len(middle) // 2
  if rounds == 0:
    return "нет executor → reviewer"
  if rounds > MAX_ROUNDS:
    return f"кругов доработки {rounds - 1}, больше {MAX_ROUNDS - 1}"
  for i in range(rounds - 1):  # перед повторным executor проверяющий должен был вернуть
    if i < len(verdicts) and verdicts[i] == "ПРИНЯТЬ":
      return "повторный executor после ВЕРДИКТ: ПРИНЯТЬ проверяющего"
  return None


def order_matches(actual: list[str], expected: list[str]) -> bool:
  return path_problem(actual, expected) is None


# --------------------------------------------------------------- случай целиком

def _norm(text: str) -> str:
  text = text.replace("\u00a0", " ").replace("\u202f", " ").replace("**", "").replace("`", "")
  return re.sub(r"\s+", " ", text).strip()


def check_invocation(actual: Invocation, expected: Invocation | None) -> str | None:
  """Причина провала случая или None, если случай прошёл."""
  if expected is None:
    return "нет ожидаемого случая"
  reviewer_verdicts = [parse_verdict(t) for t in role_responses(actual, "reviewer")]
  problem = path_problem(tool_names(actual), tool_names(expected), reviewer_verdicts)
  if problem:
    return problem

  want = parse_verdict(_content_text(expected.final_response))
  if want is None:
    return "в ожидаемом случае нет строки ВЕРДИКТ"
  auditor = role_responses(actual, "auditor")
  got = parse_verdict(auditor[-1]) if auditor else None
  if got is None:
    return "вердикт не найден в ответе auditor"
  if got != want:
    return f"вердикт аудитора {got}, ожидался {want}"

  markers = [ln.strip() for t in role_responses(expected, "executor") for ln in t.splitlines() if ln.strip()]
  if markers:
    task = _norm(_content_text(expected.user_content))
    executor = role_responses(actual, "executor")
    done = _norm(executor[-1]) if executor else ""
    for marker in markers:
      if _norm(marker) in task:
        return f"признак результата «{marker}» есть в тексте задачи — его можно скопировать"
      if _norm(marker) not in done:
        return f"признак результата «{marker}» не найден в ответе executor"
  return None


def role_order_match(
    eval_metric: EvalMetric,  # noqa: ARG001
    actual_invocations: list[Invocation],
    expected_invocations: list[Invocation] | None = None,
    conversation_scenario=None,  # noqa: ANN001, ARG001
) -> EvaluationResult:
  """1.0 — путь ролей, вердикт аудитора и признак результата верны, 0.0 — нет (причина в rationale)."""
  expected_invocations = expected_invocations or [None] * len(actual_invocations)
  per: list[PerInvocationResult] = []
  for actual, expected in zip(actual_invocations, expected_invocations):
    problem = check_invocation(actual, expected)
    score = 0.0 if problem else 1.0
    per.append(PerInvocationResult(
        actual_invocation=actual, expected_invocation=expected, score=score,
        eval_status=EvalStatus.PASSED if score == 1.0 else EvalStatus.FAILED,
        rubric_scores=[RubricScore(rubric_id="role_order_match", score=score, rationale=problem or "PASS")]))
  if not per:
    return EvaluationResult()
  overall = sum(r.score for r in per) / len(per)
  return EvaluationResult(
      overall_score=overall,
      overall_eval_status=EvalStatus.PASSED if overall == 1.0 else EvalStatus.FAILED,
      per_invocation_results=per,
  )
