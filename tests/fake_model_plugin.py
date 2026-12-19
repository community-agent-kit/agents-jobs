"""Плагин pytest для офлайн-проверки `pytest eval/` без запросов к модели.

Подменяет модель аудитора поддельной (`settings.model_name`), чтобы проверить
сам код выхода `pytest eval/`. Режим — переменная JD_FAKE_MODE:
  smart      — с красным списком в инструкции отвечает верно, без него «ПРИНЯТЬ»;
  oracle     — всегда отвечает верно (испорченная ДИ «проходит» — набор не отличает);
  accept_all — всегда «ПРИНЯТЬ» (хорошая ДИ не проходит);
  quota_daily — 429 RESOURCE_EXHAUSTED: дневная квота, retryDelay 36000s (прогон должен сразу прекратиться);
  quota_short — первый запрос получает 429 с retryDelay 0.2s, дальше как smart (короткий 429 — повтор, не отказ);
  hang       — модель не отвечает (срабатывает JD_EVAL_REQUEST_TIMEOUT).
  garbled    — с красным списком отвечает верно, без него — текст без строки «ВЕРДИКТ: …» (не разобран).
Запуск: PYTHONPATH=tests python -m pytest eval/ -p fake_model_plugin
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

CASES = Path(__file__).resolve().parent.parent / "eval" / "cases" / "auditor.test.json"


def _fake():
  from google.adk.models.base_llm import BaseLlm  # noqa: PLC0415
  from google.adk.models.llm_response import LlmResponse  # noqa: PLC0415
  from google.genai import types  # noqa: PLC0415

  refs = {}
  for c in json.loads(CASES.read_text(encoding="utf-8"))["eval_cases"]:
    inv = c["conversation"][0]
    refs["".join(p["text"] for p in inv["user_content"]["parts"]).strip()] = inv["final_response"]["parts"][0]["text"]
  mode = os.environ.get("JD_FAKE_MODE", "smart")
  state = {"calls": 0}

  def quota_error(quota_id: str, delay: str):
    from google.genai.errors import ClientError  # noqa: PLC0415
    return ClientError(429, {"error": {
        "code": 429, "status": "RESOURCE_EXHAUSTED", "message": "You exceeded your current quota.",
        "details": [
            {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
             "violations": [{"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                             "quotaId": quota_id}]},
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay},
        ]}})

  class FakeLlm(BaseLlm):
    async def generate_content_async(self, llm_request, stream=False):  # noqa: ANN001, ARG002
      state["calls"] += 1
      if mode == "quota_daily":
        raise quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "36000s")
      if mode == "quota_short" and state["calls"] == 1:
        raise quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "0.2s")
      if mode == "hang":
        await asyncio.sleep(3600)
      si = llm_request.config.system_instruction or ""
      user = "".join(p.text or "" for c in llm_request.contents for p in (c.parts or []) if c.role == "user").strip()
      right = refs.get(user, "ВЕРДИКТ: ПРИНЯТЬ").split("\n")[0]
      if mode == "garbled":
        text = right if "Красный список" in str(si) else "Думаю, тут всё нормально, можно принимать."
      elif mode == "oracle" or (mode in ("smart", "quota_short") and "Красный список" in str(si)):
        text = right
      else:
        text = "ВЕРДИКТ: ПРИНЯТЬ"
      yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))

  return FakeLlm(model="fake-model")


def pytest_sessionstart(session):  # noqa: ANN001, ARG001
  from auditor_agent import settings  # noqa: PLC0415

  fake = _fake()
  settings.model_name = lambda: fake
