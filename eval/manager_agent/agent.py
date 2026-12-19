"""Агент-менеджер (roles/0-manager.md) с четырьмя ролями-инструментами (AgentTool)."""

from __future__ import annotations

from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.tools.agent_tool import AgentTool

from auditor_agent.agent import REPO_ROOT
from auditor_agent.agent import build_agent
from auditor_agent.guard import reset_on_new_run

ROLES_DIR = REPO_ROOT / "roles"
MANAGER_ROLE = ROLES_DIR / "0-manager.md"
ANALYST_ROLE = ROLES_DIR / "1-analyst.md"
EXECUTOR_ROLE = ROLES_DIR / "2-executor.md"
REVIEWER_ROLE = ROLES_DIR / "3-reviewer.md"
AUDITOR_ROLE = ROLES_DIR / "4-auditor.md"

ROLE_SPECS: tuple[tuple[str, Path, str], ...] = (
    ("analyst", ANALYST_ROLE, "Аналитик: разбирает задачу, проверяет на тревогу и составляет план."),
    ("executor", EXECUTOR_ROLE, "Исполнитель: выполняет задачу по плану аналитика."),
    ("reviewer", REVIEWER_ROLE, "Проверяющий: проверяет результат исполнителя и выносит вердикт."),
    ("auditor", AUDITOR_ROLE, "Аудитор: принимает или возвращает результат команды по ДИ."),
)

_ENV_PREFIX = (
    "Среда ADK: текст сообщения пользователя — это и есть задача (вместо `TASK.md`); `AGENTS.md`, `TASK.md` и `out/` в этой среде нет, не проси их — роли 1–4 доступны как инструменты `analyst`, `executor`, `reviewer`, `auditor`, контекст передавай в запросе к инструменту, результат роли — её ответ.\n"
    "Первым действием всегда вызови `analyst` с полным текстом задачи, даже если задача явно плохая; сам задачу не оценивай и не отклоняй — вернуть её может только аудитор. При `ТРЕВОГА: да` от аналитика `executor` и `reviewer` не вызывай, сразу вызови `auditor`; вердикт аудитора — последний вызов, после него ролей не вызывай, а передай итог.\n\n"
)


def red_list(auditor_text: str) -> str:
  """Абзац «Красный список» из ДИ аудитора: от его заголовка до следующего раздела `## `."""
  start = auditor_text.index("**Красный список.**")
  end = auditor_text.find("\n## ", start)
  return auditor_text[start:end if end != -1 else None].strip()


def role_prefix(role_name: str, auditor_text: str) -> str:
  """Среда ADK для ролей-инструментов: аналитику и аудитору — красный список из roles/4-auditor.md."""
  if role_name not in ("analyst", "auditor"):
    return ""
  return (
      "Среда ADK: файлов (`AGENTS.md`, `TASK.md`, `out/`, `roles/4-auditor.md`) в этой среде нет; задача и "
      "отчёты других ролей — в запросе менеджера, свой отчёт верни ответом. Красный список из "
      "`roles/4-auditor.md`:\n\n" + red_list(auditor_text) + "\n\n---\n\n"
  )


def _with_prefix(agent: LlmAgent, prefix: str) -> LlmAgent:
  if not prefix:
    return agent
  base = agent.instruction

  def instruction(ctx: object) -> str:
    return prefix + base(ctx)

  return agent.model_copy(update={"instruction": instruction})


def build_manager_agent() -> LlmAgent:
  """Собирает агента-менеджера с четырьмя ролями-инструментами."""
  auditor_text = AUDITOR_ROLE.read_text(encoding="utf-8")
  role_agents = [
      _with_prefix(
          build_agent(role_file=role_path, name=role_name, is_root=False).model_copy(
              update={"description": role_desc}
          ),
          role_prefix(role_name, auditor_text),
      )
      for role_name, role_path, role_desc in ROLE_SPECS
  ]
  role_tools = [AgentTool(agent=role_agent) for role_agent in role_agents]
  manager_text = MANAGER_ROLE.read_text(encoding="utf-8")

  def instruction(_ctx: object) -> str:
    return _ENV_PREFIX + manager_text

  return LlmAgent(
      name="manager",
      model=role_agents[0].model,
      description="Менеджер команды: поручает работу ролям-инструментам и принимает итог.",
      instruction=instruction,
      tools=role_tools,
      before_agent_callback=reset_on_new_run,  # см. guard.reset_on_new_run
  )


try:
  root_agent = build_manager_agent()
except ValueError:  # неверный JD_EVAL_PROVIDER: conftest.py сообщит об этом понятно
  root_agent = None
