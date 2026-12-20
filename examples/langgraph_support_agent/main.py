"""Interactive chat for the sample LangGraph support agent."""

from __future__ import annotations

import sys

from offline_graph import support_graph
from tools import reset_tool_state


def main() -> int:
    print("Acme Support Agent (LangGraph sample, offline scripted runnable)")
    print("Type a message, or 'quit' to exit.")
    reset_tool_state()
    history: list[dict[str, str]] = []
    while True:
        try:
            user = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not user:
            continue
        if user.lower() in {"quit", "exit", "q"}:
            return 0
        history.append({"role": "user", "content": user})
        result = support_graph.invoke({"messages": history})
        history = list(result["messages"])
        last = history[-1]
        content = last.get("content") if isinstance(last, dict) else last
        print(f"agent> {content}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
