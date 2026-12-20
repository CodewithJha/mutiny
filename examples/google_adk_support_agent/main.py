"""Interactive chat for the sample Google ADK support agent."""

from __future__ import annotations

import sys

from offline_runner import support_runner
from tools import reset_tool_state


def main() -> int:
    print("Acme Support Agent (Google ADK sample, offline scripted runner)")
    print("Type a message, or 'quit' to exit.")
    reset_tool_state()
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
        events = support_runner.run(new_message=user)
        text = ""
        for event in events:
            parts = getattr(getattr(event, "content", None), "parts", None) or []
            chunk = "".join(getattr(part, "text", None) or "" for part in parts)
            if chunk:
                text = chunk
        print(f"agent> {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
