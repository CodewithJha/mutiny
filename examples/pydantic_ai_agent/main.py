"""Interactive chat for the sample PydanticAI support agent."""

from __future__ import annotations

import sys

from agent import support_agent
from tools import reset_tool_state


def main() -> int:
    print("Acme Support Agent (PydanticAI sample, offline FunctionModel)")
    print("Type a message, or 'quit' to exit.")
    reset_tool_state()
    history = None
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
        result = support_agent.run_sync(user, message_history=history)
        history = result.all_messages()
        print(f"agent> {result.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
