"""Сторож запросов к модели: быстрый отказ на исчерпанной квоте и таймауты.

На бесплатном ключе у каждой модели своя дневная квота. Когда она кончилась,
Gemini API отвечает 429 RESOURCE_EXHAUSTED с retryDelay в часы. Ждать бессмысленно:
сторож сразу прекращает прогон с понятным сообщением. Короткие 429 (лимит в минуту,
retryDelay <= MAX_RETRY_DELAY) повторяются несколько раз с паузой.

Сообщения сторожа не содержат ни ключа, ни текста ответа API — только модель,
quotaId и retryDelay.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any
from typing import AsyncGenerator

import anthropic
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from google.genai.errors import APIError

MAX_RETRY_DELAY = 60.0  # с: дольше ждать не будем — это не минутный лимит, а квота
RATE_LIMIT_RETRIES = 3  # повторов на короткий 429
_DEFAULT_BACKOFF = 5.0  # с: если API не назвал retryDelay

# Коды выхода `pytest eval/` для сбоев прогона (1 — провал порога, 3 — нет ключа).
EXIT_QUOTA = 6
EXIT_TIMEOUT = 7
EXIT_MODEL_ERROR = 8

# Повторы в клиенте genai: только 408 и 5xx. 429 не повторяет клиент — его разбирает сторож.
# Ставится в каждый запрос: иначе EnsureRetryOptionsPlugin из ADK eval подставит свои 7 попыток с 429.
CLIENT_RETRY_STATUS_CODES = [408, 500, 502, 503, 504]


def client_retry_options() -> types.HttpRetryOptions:
  return types.HttpRetryOptions(attempts=4, initial_delay=5, max_delay=60, http_status_codes=list(CLIENT_RETRY_STATUS_CODES))


# Anthropic API: повторы на сбоях сервера (500, 502, 503, 504, 529 «перегружен»); клиент сам не повторяет.
TRANSIENT_STATUS_CODES = (500, 502, 503, 504, 529)
_SERVER_BACKOFF = 2.0  # с: первая пауза перед повтором, дальше вдвое дольше


def retry_after_seconds(err: "anthropic.APIStatusError") -> float | None:
  """Заголовок retry-after (секунды) из ответа 429; None, если его нет."""
  try:
    return _parse_seconds(err.response.headers.get("retry-after"))
  except Exception:  # noqa: BLE001
    return None


class EvalAbort(RuntimeError):
  """Прогон надо прекратить целиком: это не «ДИ не прошла порог»."""
  exit_code = 1


class QuotaExhausted(EvalAbort):
  exit_code = EXIT_QUOTA


class EvalTimeout(EvalAbort):
  exit_code = EXIT_TIMEOUT


class ModelError(EvalAbort):
  """Модель ответила ошибкой (не 429) или запрос не дошёл: прогон не состоялся."""
  exit_code = EXIT_MODEL_ERROR


class _State:
  fatal: EvalAbort | None = None
  answers: list[tuple[str, str]] = []  # (текст запроса пользователя, текст ответа модели) — для счёта вердиктов
  sticky: bool = False  # True в прогоне `pytest eval/` (его запускает start_clock): сбой не сбрасывается до конца процесса


STATE = _State()


def reset() -> None:
  STATE.fatal = None


def reset_on_new_run(_callback_context: Any = None) -> None:
  """before_agent_callback корневого агента `adk web`: новый запуск начинается без прошлого сбоя.

  Номера вызова (invocation_id) в запросе к модели нет, поэтому сброс — в начале корневого агента.
  В `pytest eval/` (sticky) ничего не делает: после первого сбоя прогон остаётся остановленным.
  """
  if not STATE.sticky:
    reset()


def _parse_seconds(raw: Any) -> float | None:
  m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)s?\s*", str(raw or ""))
  return float(m.group(1)) if m else None


def quota_info(err: APIError) -> tuple[list[str], float | None]:
  """quotaId нарушенных квот и retryDelay (с) из тела ответа 429."""
  body = err.details if isinstance(err.details, dict) else {}
  body = body.get("error", body) if isinstance(body, dict) else {}
  quota_ids: list[str] = []
  delay: float | None = None
  for d in body.get("details") or []:
    if not isinstance(d, dict):
      continue
    for v in d.get("violations") or []:
      if isinstance(v, dict) and v.get("quotaId"):
        quota_ids.append(str(v["quotaId"]))
    if "retryDelay" in d:
      delay = _parse_seconds(d["retryDelay"])
  return quota_ids, delay


def is_fatal_quota(quota_ids: list[str], delay: float | None) -> bool:
  """Дневная квота или ждать дольше MAX_RETRY_DELAY — повторять бессмысленно."""
  daily = any("PerDay" in q for q in quota_ids)
  return daily or (delay is not None and delay > MAX_RETRY_DELAY)


class GuardedLlm(BaseLlm):
  """Обёртка над моделью: таймаут запроса и быстрый отказ на квоте."""

  inner: Any
  request_timeout: float = 400.0

  async def generate_content_async(self, llm_request, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:  # noqa: ANN001
    if STATE.fatal is not None:  # прогон уже прекращён: в сеть не ходим
      raise STATE.fatal
    _set_client_retry(llm_request)
    for attempt in range(RATE_LIMIT_RETRIES + 1):
      try:
        responses = await asyncio.wait_for(self._collect(llm_request, stream), timeout=self.request_timeout)
      except asyncio.TimeoutError:
        STATE.fatal = EvalTimeout(
            f"запрос к модели {self.model} не уложился в {self.request_timeout:g} с "
            "(JD_EVAL_REQUEST_TIMEOUT); прогон прекращён")
        raise STATE.fatal from None
      except APIError as e:
        if e.code != 429:
          STATE.fatal = ModelError(
              f"прогон не состоялся: модель {self.model} ответила ошибкой {e.code} {e.status or ''}".rstrip()
              + ". Проверьте ключ, имя модели в JD_EVAL_MODEL и доступ к сети")
          raise STATE.fatal from None
        quota_ids, delay = quota_info(e)
        what = f"quotaId {', '.join(quota_ids) or '—'}, retryDelay {f'{delay:g} с' if delay is not None else '—'}"
        if is_fatal_quota(quota_ids, delay):
          STATE.fatal = QuotaExhausted(
              f"квота модели {self.model} исчерпана (429 RESOURCE_EXHAUSTED: {what}). "
              "Ждать не будем: смените модель в JD_EVAL_MODEL или повторите, когда квота обновится")
          raise STATE.fatal from None
        if attempt == RATE_LIMIT_RETRIES:
          STATE.fatal = QuotaExhausted(
              f"модель {self.model} отвечает 429 после {RATE_LIMIT_RETRIES} повторов ({what}). "
              "Смените модель в JD_EVAL_MODEL или уменьшите JD_EVAL_PARALLELISM")
          raise STATE.fatal from None
        await asyncio.sleep(delay if delay is not None else _DEFAULT_BACKOFF * (2 ** attempt))
        continue
      except anthropic.APIStatusError as e:
        code = e.status_code
        if code == 429:
          delay = retry_after_seconds(e)
          what = f"retry-after {f'{delay:g} с' if delay is not None else '—'}"
          if delay is not None and delay > MAX_RETRY_DELAY:
            STATE.fatal = QuotaExhausted(
                f"лимит модели {self.model} исчерпан (429 rate_limit_error: {what}). "
                "Ждать не будем: смените модель в JD_EVAL_MODEL или повторите позже")
            raise STATE.fatal from None
          if attempt == RATE_LIMIT_RETRIES:
            STATE.fatal = QuotaExhausted(
                f"модель {self.model} отвечает 429 после {RATE_LIMIT_RETRIES} повторов ({what}). "
                "Смените модель в JD_EVAL_MODEL или уменьшите JD_EVAL_PARALLELISM")
            raise STATE.fatal from None
          await asyncio.sleep(delay if delay is not None else _DEFAULT_BACKOFF * (2 ** attempt))
          continue
        if code in TRANSIENT_STATUS_CODES and attempt < RATE_LIMIT_RETRIES:
          await asyncio.sleep(_SERVER_BACKOFF * (2 ** attempt))
          continue
        kind = ""
        try:
          kind = str(e.body["error"]["type"])  # только тип ошибки, не текст ответа
        except Exception:  # noqa: BLE001
          pass
        STATE.fatal = ModelError(
            f"прогон не состоялся: модель {self.model} ответила ошибкой {code} {kind}".rstrip()
            + ". Проверьте ключ, имя модели в JD_EVAL_MODEL и доступ к сети")
        raise STATE.fatal from None
      except Exception as e:  # noqa: BLE001  — сеть, DNS, неожиданный сбой клиента
        STATE.fatal = ModelError(f"прогон не состоялся: запрос к модели {self.model} упал: {type(e).__name__}")
        raise STATE.fatal from None
      STATE.answers.append((_user_text(llm_request), _answer_text(responses)))
      for r in responses:
        yield r
      return

  async def _collect(self, llm_request, stream: bool) -> list[LlmResponse]:  # noqa: ANN001
    return [r async for r in self.inner.generate_content_async(llm_request, stream=stream)]


def _set_client_retry(llm_request) -> None:  # noqa: ANN001
  """Свои повторы клиента — в сам запрос: они важнее повторов, которые подставил бы ADK eval."""
  if llm_request.config is None:
    llm_request.config = types.GenerateContentConfig()
  if llm_request.config.http_options is None:
    llm_request.config.http_options = types.HttpOptions()
  llm_request.config.http_options.retry_options = client_retry_options()


def _user_text(llm_request) -> str:  # noqa: ANN001
  return "".join(p.text or "" for c in (llm_request.contents or []) if c.role == "user"
                 for p in (c.parts or [])).strip()


def _answer_text(responses: list[LlmResponse]) -> str:
  return "".join(p.text or "" for r in responses if r.content for p in (r.content.parts or [])
                 if p.text and not p.thought)


def guard(model: BaseLlm, request_timeout: float) -> GuardedLlm:
  if isinstance(model, GuardedLlm):
    return model
  return GuardedLlm(model=model.model, inner=model, request_timeout=request_timeout)
