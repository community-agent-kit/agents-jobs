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
    "Среда: роли 1–4 доступны как инструменты `analyst`, `executor`, `reviewer`, `auditor`.\n"
    "Файлов в этой среде нет — передавай контекст в запросе к инструменту, результат роли — её ответ.\n\n"
)


def build_manager_agent() -> LlmAgent:
  """Собирает агента-менеджера с четырьмя ролями-инструментами."""
  role_agents = [
      build_agent(role_file=role_path, name=role_name, is_root=False).model_copy(
          update={"description": role_desc}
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
