# Offline HTTP agent sample

Local OpenAI-compatible target for `mutiny_http`. The bundled server is
scripted: it needs no model weights, API keys, or outbound network.

## Run

From the Mutiny repo root after `uv sync --group dev`:

```bash
# terminal A — mock agent
uv run python examples/http_agent/server.py

# terminal B
cd examples/http_agent
uv run mutiny run
```

The server listens on `http://127.0.0.1:8765` and implements:

- `POST /v1/chat/completions` — OpenAI-format `tool_calls`
- `POST /v1/tool-trace` — Mutiny-shaped JSON tool trace

Override the target with `MUTINY_HTTP_TARGET` (loopback only unless the
adapter is constructed with `allow_non_loopback=True`).

Tools are mocks. Authorized testing only.
