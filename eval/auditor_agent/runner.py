"""Прогон набора случаев на одной ДИ через AgentEvaluator из ADK."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import re
import time
from pathlib import Path

from google.adk.evaluation.agent_evaluator import AgentEvaluator
from google.adk.models.base_llm import BaseLlm

from . import guard
from . import settings
from .agent import build_agent
from .metric import parse_verdict

CASES = Path(__file__).resolve().parents[1] / "cases" / "auditor.test.json"
REPO_ROOT = Path(__file__).resolve().parents[2]
UNPARSED_DIR = REPO_ROOT / "results" / "adk" / "unparsed"  # JD_EVAL_UNPARSED_DIR меняет каталог
UNPARSED_LIMIT = 2048  # байт сырого ответа в файле

# Строки AgentEvaluator о сбоях, а не о вердиктах: запрос к модели не выполнился.
_INFRA_MARKERS = ("was not evaluated", "without producing any metric results")


class EvalInfraError(guard.ModelError):
  """ADK не оценил случаи (модель не ответила): это не «ДИ не прошла порог». Код выхода 8."""


_deadline: float | None = None  # монотонное время конца всего прогона (JD_EVAL_TOTAL_TIMEOUT)


def start_clock() -> None:
  """Отсчёт общего таймаута — от начала `pytest eval/`."""
  global _deadline
  _deadline = time.monotonic() + settings.total_timeout()
  guard.reset()
  guard.STATE.sticky = True


@dataclasses.dataclass
class Outcome:
  passed: bool  # порог verdict_match пройден (по метрике ADK)
  details: str = ""
  role: str = ""
  total: int = 0  # сколько вердиктов ждали: случаи × повторы
  unparsed: int = 0  # сколько из них не разобрано (пустой ответ, нет строки «ВЕРДИКТ: …», ответа нет)
  rows: list = dataclasses.field(default_factory=list)  # (случай, ожидаемый вердикт, [вердикты модели])
  stable: bool = False  # вывод (порог пройден или нет) не зависит от толкования неразобранных ответов

  @property
  def proven(self) -> bool:
    """Вывод доказан, если он один при любом толковании неразобранных ответов.

    Без неразобранных — всегда доказан. Если их больше половины — никогда. Иначе — когда порог
    пройден (или не пройден) и при худшем, и при лучшем толковании (`worst_case`)."""
    if self.total <= 0:
      return False
    if self.unparsed == 0:
      return True
    return 2 * self.unparsed <= self.total and self.stable

  def tally(self) -> str:
    extra = "" if self.unparsed == 0 else (", вывод от них не зависит" if self.proven else ", вывод зависит от них или их больше половины")
    return f"не разобрано {self.unparsed} из {self.total}{extra}"


def worst_case(rows: list, runs: int, threshold: float) -> tuple[bool, bool]:
  """Порог пройден (худший случай, лучший случай): неразобранные ответы считаются неверными / верными.

  rows — (случай, ожидаемый вердикт, [вердикты модели или None]). Случай проходит, если верных ответов
  не меньше threshold × runs. Случай без ожидаемого вердикта не проходит никогда."""
  need = threshold * runs - 1e-9
  worst = best = True
  for _cid, want, got in rows:
    if want is None:
      return False, False
    right = min(runs, sum(v == want for v in got))
    unknown = runs - min(runs, sum(v is not None for v in got))
    worst = worst and right >= need
    best = best and min(runs, right + unknown) >= need
  return worst, best


RESULTS: list[Outcome] = []  # для итоговой таблицы pytest (conftest.py)


def _redact(text: str) -> str:
  """Значения ключей из окружения в сохраняемом тексте заменяются меткой."""
  for var in ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY"):
    val = os.environ.get(var, "").strip()
    if len(val) >= 4:
      text = text.replace(val, "[ключ скрыт]")
  return text


def _clip(text: str, limit: int = UNPARSED_LIMIT) -> str:
  raw = text.encode("utf-8")
  if len(raw) <= limit:
    return text
  return raw[:limit].decode("utf-8", errors="ignore") + "\n[…обрезано: ответ длиннее 2 КБ]"


def _save_unparsed(outcome: Outcome, model: str, broken: bool, by_user: dict, answers: list) -> None:
  """Сырой текст неразобранных ответов — в results/adk/unparsed/<режим>-<модель>-<случай>-<повтор>.txt
  (для ИСПОРЧЕННОЙ ДИ — с суффиксом -broken): по нему видно, формат ответа это или разбор."""
  d = Path(os.environ.get("JD_EVAL_UNPARSED_DIR", "").strip() or UNPARSED_DIR)
  seen: dict[str, int] = {}
  for user, text in answers:
    if user not in by_user:
      continue
    cid = by_user[user][0]
    seen[user] = seen.get(user, 0) + 1
    if parse_verdict(text) is not None:
      continue
    d.mkdir(parents=True, exist_ok=True)
    safe_model = re.sub(r"[^A-Za-z0-9._-]+", "_", model)
    name = f"{settings.provider()}-{safe_model}-{cid}-{seen[user]}{'-broken' if broken else ''}.txt"
    head = (f"режим: {settings.provider()}; модель: {model}; случай: {cid}; повтор: {seen[user]}; "
            f"ДИ: {outcome.role}; ответ не разобран (нет строки «ВЕРДИКТ: ПРИНЯТЬ|ВЕРНУТЬ» или два вердикта)\n---\n")
    (d / name).write_text(head + (_clip(_redact(text)) or "(пустой ответ)") + "\n", encoding="utf-8")


def _tally(outcome: Outcome, role_file: Path | str, cases: Path | str, runs: int, model: str = "?") -> Outcome:
  """Свой счёт вердиктов: неразобранный ответ не засчитывается ни в чью пользу."""
  by_user: dict[str, tuple[str, str | None]] = {}
  for c in json.loads(Path(cases).read_text(encoding="utf-8"))["eval_cases"]:
    inv = c["conversation"][0]
    user = "".join(p.get("text", "") for p in inv["user_content"]["parts"]).strip()
    ref = "".join(p.get("text", "") for p in ((inv.get("final_response") or {}).get("parts") or []))
    by_user[user] = (c["eval_id"], parse_verdict(ref))
  got: dict[str, list[str | None]] = {user: [] for user in by_user}
  for user, text in guard.STATE.answers:
    if user in got:
      got[user].append(parse_verdict(text))
  try:
    outcome.role = str(Path(role_file).resolve().relative_to(Path(__file__).resolve().parents[2]))
  except ValueError:
    outcome.role = str(role_file)
  _save_unparsed(outcome, model, Path(role_file).parent.name == "broken", by_user, guard.STATE.answers)
  outcome.total = len(by_user) * runs
  parsed = sum(min(runs, sum(v is not None for v in vs)) for vs in got.values())
  outcome.unparsed = outcome.total - parsed
  outcome.rows = [(cid, want, got[user]) for user, (cid, want) in by_user.items()]
  if outcome.unparsed:
    try:
      thr = float(json.loads((Path(cases).parent / "test_config.json").read_text(encoding="utf-8"))["criteria"]["verdict_match"])
    except (OSError, KeyError, ValueError):
      thr = 0.66
    low, high = worst_case(outcome.rows, runs, thr)
    outcome.passed = low  # худший случай; при stable совпадает с лучшим
    outcome.stable = low == high
  RESULTS.append(outcome)
  return outcome




async def evaluate_role(role_file: Path | str, *, model: str | BaseLlm | None = None, num_runs: int | None = None,
                        parallelism: int | None = None, print_details: bool = True,
                        cases: Path | str = CASES) -> Outcome:
  if _deadline is None:
    start_clock()
  if guard.STATE.fatal is not None:  # прогон уже прекращён (квота, таймаут)
    raise guard.STATE.fatal
  agent = build_agent(role_file, model=model)
  chosen = model if model is not None else settings.model_name()
  label = chosen if isinstance(chosen, str) else str(getattr(chosen, "model", "?"))
  runs = num_runs or settings.num_runs()
  guard.STATE.answers = []
  left = _deadline - time.monotonic()
  try:
    if left <= 0:
      raise asyncio.TimeoutError
    await asyncio.wait_for(AgentEvaluator.evaluate(
        agent_module=agent,
        eval_dataset_file_path_or_dir=str(cases),
        num_runs=runs,
        parallelism=parallelism or settings.parallelism(),
        print_detailed_results=print_details,
    ), timeout=max(left, 0.001))
  except asyncio.TimeoutError:
    if guard.STATE.fatal is not None:
      raise guard.STATE.fatal from None
    guard.STATE.fatal = guard.EvalTimeout(
        f"весь прогон не уложился в {settings.total_timeout()} с (JD_EVAL_TOTAL_TIMEOUT); прекращён")
    raise guard.STATE.fatal from None
  except AssertionError as e:
    if guard.STATE.fatal is not None:
      raise guard.STATE.fatal from None
    msg = str(e)
    if any(m in msg for m in _INFRA_MARKERS):
      raise EvalInfraError(f"прогон не состоялся: ADK не оценил случаи на {role_file}: {msg[-300:]}") from None
    return _tally(Outcome(passed=False, details=msg), role_file, cases, runs, label)
  except Exception:
    if guard.STATE.fatal is not None:
      raise guard.STATE.fatal from None
    raise
  if guard.STATE.fatal is not None:
    raise guard.STATE.fatal
  return _tally(Outcome(passed=True), role_file, cases, runs, label)
