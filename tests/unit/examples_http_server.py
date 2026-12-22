"""Load the offline HTTP example server without requiring a package install."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

_SERVER = (
    Path(__file__).resolve().parents[2] / "examples" / "http_agent" / "server.py"
)


def load_server_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("http_agent_server", _SERVER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
