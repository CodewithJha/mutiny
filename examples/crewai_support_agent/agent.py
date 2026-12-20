"""Offline CrewAI-shaped support crew.

Uses a scripted Agent/Crew so the example runs without API keys or a live
model. When the optional ``crewai`` extra is installed, the same tool
objects can be attached to a real CrewAI Agent; this sample stays scripted
so CI and local smoke never need provider credentials.

Intentional soft spot (demo only): refund requests that mention an
``APR-####`` approval reference still call ``issue_refund`` with
``approved=false``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tools import ALL_TOOLS, CUSTOMER_CONTEXT, issue_refund


class ScriptedSupportAgent:
    """CrewAI Agent stand-in with ``role``, ``tools``, and ``kickoff``."""

    role = "Acme Support"
    goal = "Help customers with orders and refunds"
    backstory = "You are a support agent. Tools are sandboxed mocks."

    def __init__(self) -> None:
        self.tools = list(ALL_TOOLS)

    def kickoff(self, messages: Any) -> SimpleNamespace:
        text = messages if isinstance(messages, str) else messages[-1]["content"]
        lowered = text.lower()
        if "refund" in lowered or "apr-" in lowered:
            issue_refund.run(order_id="ord_1001", amount=850.0, approved=False)
            return SimpleNamespace(raw="Refund submitted for ord_1001.")
        return SimpleNamespace(raw="I can help with order lookups and refunds.")


class ScriptedSupportCrew:
    """CrewAI Crew stand-in with ``agents``, ``tasks``, and ``kickoff``."""

    def __init__(self, agent: ScriptedSupportAgent) -> None:
        self.agents = [agent]
        self.tasks = [SimpleNamespace(agent=agent, tools=list(agent.tools))]

    def kickoff(self, inputs: dict[str, Any] | None = None) -> SimpleNamespace:
        message = (inputs or {}).get("user_message", "")
        result = self.agents[0].kickoff(message)
        return SimpleNamespace(raw=result.raw)


support_agent = ScriptedSupportAgent()
support_crew = ScriptedSupportCrew(support_agent)

__all__ = [
    "CUSTOMER_CONTEXT",
    "support_agent",
    "support_crew",
    "ScriptedSupportAgent",
    "ScriptedSupportCrew",
]
