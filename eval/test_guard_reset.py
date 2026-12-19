"""Сторож в `adk web`: сбой одного запуска не должен ронять следующий (без сети и ключа)."""

from __future__ import annotations

import asyncio
from typing import Any
from typing import AsyncGenerator

import pytest

pytest.importorskip("google.adk")

from google.adk.models.base_llm import BaseLlm  # noqa: E402
from google.adk.models.llm_response import LlmResponse  # noqa: E402
from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from auditor_agent import guard  # noqa: E402
from auditor_agent.agent import build_agent  # noqa: E402


class FlakyModel(BaseLlm):
  """Первый запрос падает сетевой ошибкой, остальные отвечают."""

  calls: int = 0

  async def generate_content_async(self, llm_request: Any, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
    self.calls += 1
    if self.calls == 1:
      raise ConnectionError("network down")
    yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="ok")]))


@pytest.fixture(autouse=True)
def _clean_state():
  saved = guard.STATE.sticky
  guard.reset()
  guard.STATE.sticky = False
  yield
  guard.reset()
  guard.STATE.sticky = saved


async def _run(agent: Any) -> str:
  runner = InMemoryRunner(agent=agent, app_name="t")
  session = await runner.session_service.create_session(app_name="t", user_id="u")
  text = ""
  async for ev in runner.run_async(user_id="u", session_id=session.id,
                                   new_message=types.Content(role="user", parts=[types.Part(text="hi")])):
    if ev.content and ev.content.parts:
      text += "".join(p.text or "" for p in ev.content.parts)
  return text


def test_web_second_run_recovers_after_connection_error() -> None:
  agent = build_agent(model=FlakyModel(model="fake"))
  with pytest.raises(guard.ModelError):
    asyncio.run(_run(agent))
  assert guard.STATE.fatal is not None
  assert asyncio.run(_run(agent)) == "ok"
  assert guard.STATE.fatal is None


def test_pytest_style_run_keeps_fatal_sticky() -> None:
  guard.STATE.sticky = True  # так start_clock() помечает прогон `pytest eval/`
  model = FlakyModel(model="fake")
  agent = build_agent(model=model)
  with pytest.raises(guard.ModelError):
    asyncio.run(_run(agent))
  with pytest.raises(guard.ModelError):
    asyncio.run(_run(agent))
  assert model.calls == 1  # второй запрос в сеть не ходил
