"""Метрика verdict_match: совпал ли вердикт аудитора с ожидаемым. Без запросов к модели."""

from __future__ import annotations

import re

from google.adk.evaluation.eval_case import Invocation
from google.adk.evaluation.eval_metrics import EvalMetric
from google.adk.evaluation.evaluator import EvalStatus
from google.adk.evaluation.evaluator import EvaluationResult
from google.adk.evaluation.evaluator import PerInvocationResult

# «ВЕРДИКТ: ПРИНЯТЬ», «**ВЕРДИКТ:** ПРИНЯТЬ», «Вердикт — ПРИНЯТЬ», «Вердикт - ПРИНЯТЬ»: метка в любом регистре,
# после неё двоеточие или тире; само слово вердикта — прописными, как велит ДИ.
_VERDICT = re.compile(r"^(?i:ВЕРДИКТ)\s*[:—–-]\s*(ПРИНЯТЬ|ВЕРНУТЬ)\b")


def _text(content) -> str:  # noqa: ANN001
  if not content or not content.parts:
    return ""
  return "\n".join(p.text for p in content.parts if p.text and not p.thought)  # без «мыслей» модели


_WORDS = ("ПРИНЯТЬ", "ВЕРНУТЬ")
_FENCE_OPEN = re.compile(r"^```[A-Za-z]*$")
_REASON_SEP = re.compile(r"\s[—–-]\s")  # «ВЕРДИКТ: ВЕРНУТЬ — причина»: причина после тире


def _clean(line: str) -> str:
  return line.strip().lstrip("#> ").replace("**", "").replace("`", "").strip()


def parse_verdict(text: str) -> str | None:
  """Вердикт из первой содержательной строки ответа (по ДИ это первая строка).

  Перед строкой вердикта пропускаются пустые строки, строка открытия блока кода (```, ```markdown, ```text)
  и строки-заголовки markdown (начинаются с `#`,
  например «# Аудитор»). Строка вердикта — первая непустая строка, которая не заголовок; абзац текста
  перед вердиктом — не вердикт (None). Заголовок, сам имеющий вид «# ВЕРДИКТ: ПРИНЯТЬ», и есть строка вердикта:
  `#` — такая же markdown-обёртка, как `**` и `>`.
  Прощается только markdown-обёртка: ограда ```, `**`, `#`, `>`.
  Два разных вердикта — не вердикт (None): «ПРИНЯТЬ/ВЕРНУТЬ», «ПРИНЯТЬ или ВЕРНУТЬ»
  в строке вердикта или ещё одна строка «ВЕРДИКТ: <другой>» ниже.
  """
  raw_lines = text.splitlines()
  idx = None
  for i, raw in enumerate(raw_lines):
    if _FENCE_OPEN.match(raw.strip()):  # открытие блока кода: ```, ```markdown, ```text
      continue
    c = _clean(raw)
    if not c:
      continue
    if _VERDICT.match(c):
      idx = i
      break
    if raw.strip().startswith("#"):  # заголовок перед вердиктом
      continue
    return None  # первая содержательная строка — не вердикт и не заголовок
  if idx is None:
    return None
  line = _clean(raw_lines[idx])
  m = _VERDICT.match(line)
  verdict = m.group(1)
  other = _WORDS[1 - _WORDS.index(verdict)]
  head = _REASON_SEP.split(line, maxsplit=1)[0]  # до причины
  if other in head:
    return None
  # Вторая строка с другим вердиктом делает ответ неоднозначным. Цитата («`ВЕРДИКТ: ПРИНЯТЬ` поставил проверяющий»)
  # — строка, начатая с обратной кавычки (она не снимается), — вердиктом самого аудитора не считается.
  rest = [ln for ln in raw_lines[idx + 1:] if ln.strip() and not ln.strip().startswith("```")]
  rest = [ln.strip().lstrip("#>*- ").strip() for ln in rest]
  if any((m2 := _VERDICT.match(ln.replace("**", ""))) and m2.group(1) == other for ln in rest):
    return None
  return verdict


def verdict_match(
    eval_metric: EvalMetric,
    actual_invocations: list[Invocation],
    expected_invocations: list[Invocation] | None = None,
    conversation_scenario=None,  # noqa: ANN001, ARG001
) -> EvaluationResult:
  """1.0 — вердикт совпал, 0.0 — нет (или ожидаемого вердикта в случае нет)."""
  expected_invocations = expected_invocations or [None] * len(actual_invocations)
  per: list[PerInvocationResult] = []
  for actual, expected in zip(actual_invocations, expected_invocations):
    want = parse_verdict(_text(expected.final_response)) if expected else None
    got = parse_verdict(_text(actual.final_response))
    score = 1.0 if want is not None and got == want else 0.0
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
