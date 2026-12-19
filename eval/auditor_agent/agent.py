"""Агент-аудитор. Инструкция — файл ДИ, по умолчанию roles/4-auditor.md."""

from __future__ import annotations

import os
from functools import cached_property
from pathlib import Path

from anthropic import AsyncAnthropic

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.models.anthropic_llm import AnthropicLlm

from . import settings
from .guard import client_retry_options
from .guard import guard
from .guard import reset_on_new_run

REPO_ROOT = Path(__file__).resolve().parents[2]
GOOD_ROLE = REPO_ROOT / "roles" / "4-auditor.md"
BROKEN_ROLE = REPO_ROOT / "eval" / "broken" / "4-auditor.md"


class _Claude(AnthropicLlm):
  """AnthropicLlm: клиент создаётся при первом запросе, ключ — только из ANTHROPIC_API_KEY, без повторов клиента."""

  @cached_property
  def _anthropic_client(self) -> AsyncAnthropic:
    return AsyncAnthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"), max_retries=0)


def build_agent(role_file: Path | str = GOOD_ROLE, model: str | BaseLlm | None = None,
                name: str = "auditor", is_root: bool = True) -> LlmAgent:
  """Собирает аудитора, чья инструкция — текст файла ДИ как есть.

  Инструкция отдаётся функцией: так ADK не подставляет в неё `{переменные}`
  состояния и не меняет ни символа ДИ.
  """
  text = Path(role_file).read_text(encoding="utf-8")
  if model is None:
    model = settings.model_name()
  if isinstance(model, str):
    if settings.provider() == "gemini":
      # 5xx — несколько повторов с паузой. 429 клиент не повторяет: его разбирает сторож (guard.py),
      # чтобы на исчерпанной дневной квоте не ждать часами.
      model = Gemini(model=model, retry_options=client_retry_options())
    else:
      # Клиент Anthropic создаётся при первом запросе (ключ из ANTHROPIC_API_KEY) без своих повторов:
      # 429 и 5xx разбирает сторож (guard.py). Агент собирается и без ключа.
      model = _Claude(model=model)
  # Таймаут запроса и быстрый отказ на квоте — для любой модели, в том числе поддельной.
  model = guard(model, request_timeout=settings.request_timeout())

  def instruction(_ctx: object) -> str:
    return text

  return LlmAgent(
      name=name,
      model=model,
      description="Аудитор: принимает или возвращает результат команды по ДИ.",
      instruction=instruction,
      # В `adk web` процесс долгоживущий: сбой прошлого запуска не должен ронять новый. Только корень:
      # роли-инструменты менеджера запускаются внутри его запуска, там сбрасывать нельзя.
      before_agent_callback=reset_on_new_run if is_root else None,
  )


try:
  root_agent = build_agent()
except ValueError:  # неверный JD_EVAL_PROVIDER: conftest.py сообщит об этом понятно
  root_agent = None
