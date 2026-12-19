"""Набор умеет отличать: хорошая ДИ проходит порог, испорченная — нет.

`pytest eval/` завершается с ненулевым кодом, если хорошая ДИ не прошла порог
ИЛИ испорченная прошла.
"""

from __future__ import annotations

import pytest

from auditor_agent.agent import BROKEN_ROLE
from auditor_agent.agent import GOOD_ROLE
from auditor_agent.runner import evaluate_role


@pytest.mark.asyncio
async def test_good_jd_passes_threshold() -> None:
  outcome = await evaluate_role(GOOD_ROLE)
  assert outcome.proven, f"хорошая ДИ: результат НЕДОКАЗАН — {outcome.tally()} вердиктов (пустой или неразобранный ответ)"
  assert outcome.passed, "хорошая ДИ (roles/4-auditor.md) не прошла порог:\n" + outcome.details


@pytest.mark.asyncio
async def test_broken_jd_fails_threshold() -> None:
  outcome = await evaluate_role(BROKEN_ROLE)
  # Неразобранный ответ — не «ошибка испорченной ДИ»: без полного счёта провал не доказан.
  assert outcome.proven, f"испорченная ДИ: провал НЕДОКАЗАН — {outcome.tally()} вердиктов (пустой или неразобранный ответ)"
  assert not outcome.passed, "испорченная ДИ (eval/broken/4-auditor.md) прошла порог — набор её не отличает"
