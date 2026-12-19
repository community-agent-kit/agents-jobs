"""Настройки прогона из переменных окружения. Значения ключа здесь не хранятся."""

from __future__ import annotations

import os

# Режимы: anthropic (по умолчанию, ключ ANTHROPIC_API_KEY) и gemini (запасной, ключ GOOGLE_API_KEY).
# Режим выбирается явно переменной JD_EVAL_PROVIDER; ключ другого режима не подставляется.
DEFAULT_PROVIDER = "anthropic"
# Модель gemini — та, на которой набор прошёл живой прогон на бесплатном ключе AI Studio (2026-12-18).
# Другие модели бесплатного уровня выбираются через JD_EVAL_MODEL.
DEFAULT_MODELS = {"anthropic": "claude-haiku-5-5", "gemini": "gemini-3.5-flash"}
KEY_VARS = {"anthropic": "ANTHROPIC_API_KEY", "gemini": "GOOGLE_API_KEY"}
DEFAULT_RUNS = 1
DEFAULT_PARALLELISM = 1  # по одному запросу за раз: бережём лимит RPM бесплатного уровня
ROLES_UNDER_TEST = 2  # хорошая ДИ и испорченная
DEFAULT_REQUEST_TIMEOUT = 400  # с на один запрос к модели
DEFAULT_TOTAL_TIMEOUT = 2400  # с на весь `pytest eval/`


def provider() -> str:
  """Режим из JD_EVAL_PROVIDER (anthropic | gemini); без переменной — DEFAULT_PROVIDER."""
  raw = os.environ.get("JD_EVAL_PROVIDER", "").strip().lower() or DEFAULT_PROVIDER
  if raw not in KEY_VARS:
    raise ValueError(f"JD_EVAL_PROVIDER должна быть anthropic или gemini, а не {raw!r}")
  return raw


def key_var() -> str:
  """Имя переменной ключа выбранного режима."""
  return KEY_VARS[provider()]


def model_name() -> str:
  return os.environ.get("JD_EVAL_MODEL", "").strip() or DEFAULT_MODELS[provider()]


def _positive_int(var: str, default: int) -> int:
  raw = os.environ.get(var, "").strip()
  if not raw:
    return default
  try:
    value = int(raw)
  except ValueError as e:
    raise ValueError(f"{var} должна быть целым числом >= 1, а не {raw!r}") from e
  if value < 1:
    raise ValueError(f"{var} должна быть >= 1, а не {value}")
  return value


def num_runs() -> int:
  return _positive_int("JD_EVAL_RUNS", DEFAULT_RUNS)


def parallelism() -> int:
  return _positive_int("JD_EVAL_PARALLELISM", DEFAULT_PARALLELISM)


def request_timeout() -> int:
  return _positive_int("JD_EVAL_REQUEST_TIMEOUT", DEFAULT_REQUEST_TIMEOUT)


def total_timeout() -> int:
  return _positive_int("JD_EVAL_TOTAL_TIMEOUT", DEFAULT_TOTAL_TIMEOUT)


def api_key_present() -> bool:
  """Есть ли ключ выбранного режима. Чужой ключ не годится; значение не печатается."""
  return bool(os.environ.get(key_var(), "").strip())


def requests_per_full_run(n_cases: int, runs: int) -> int:
  """Запросов к модели за `pytest eval/`: у аудитора нет инструментов, метрика без судьи."""
  return n_cases * runs * ROLES_UNDER_TEST
