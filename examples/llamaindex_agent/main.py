"""Interactive chat for the sample LlamaIndex support agent."""

from __future__ import annotations

import asyncio
import sys

from agent import support_agent
from tools import reset_tool_state


async def _ask(user: str) -> str:
    handler = support_agent.run(user_msg=user)
    async for _event in handler.stream_events():
        pass
    result = await handler
    return str(result)


def main() -> int:
    print("Acme Support Agent (LlamaIndex sample, offline scripted FunctionAgent)")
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
        print(f"agent> {asyncio.run(_ask(user))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
