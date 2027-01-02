"""Optional bridge to the official MCP Python SDK.

Duck-typed clients work without ``mcp``. Connecting by URL, stdio command,
or an SDK server object requires the extra and ``require_mcp()``.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
from typing import Any

from mutiny_mcp.client import resolve_awaitable
from mutiny_mcp.deps import require_mcp
from mutiny_mcp.safety import assert_authorized_target


class SdkMcpClient:
    """Sync wrapper around an official SDK ``Client`` or ``ClientSession``."""

    def __init__(self, inner: Any, *, closer: Any | None = None) -> None:
        self._inner = inner
        self._closer = closer

    def list_tools(self) -> Any:
        return resolve_awaitable(self._inner.list_tools())

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        method = self._inner.call_tool
        try:
            produced = method(name, arguments)
        except TypeError:
            produced = method(name=name, arguments=arguments)
        return resolve_awaitable(produced)

    def close(self) -> None:
        if self._closer is not None:
            self._closer()
            self._closer = None


class ConnectedSdkClient:
    """Keep an SDK client connection open across Mutiny ``step`` calls."""

    def __init__(
        self,
        *,
        url: str | None = None,
        command: str | None = None,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
        server: Any | None = None,
        allow_non_loopback: bool = False,
    ) -> None:
        chosen = [item for item in (url, command, server) if item is not None]
        if len(chosen) != 1:
            raise ValueError(
                "ConnectedSdkClient requires exactly one of url=, command=, or server="
            )
        if url is not None:
            assert_authorized_target(url, allow_non_loopback=allow_non_loopback)
        self._url = url
        self._command = command
        self._args = list(args or [])
        self._env = dict(env or {})
        self._server = server
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="mutiny-mcp-sdk", daemon=True
        )
        self._thread.start()
        self._client: Any | None = None
        self._cm: Any | None = None
        try:
            self._open()
        except Exception:
            self.close()
            raise

    def list_tools(self) -> Any:
        return self._submit(self._require_client().list_tools())

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        client = self._require_client()
        method = client.call_tool
        try:
            produced = method(name, arguments)
        except TypeError:
            produced = method(name=name, arguments=arguments)
        return self._submit(produced)

    def close(self) -> None:
        if self._cm is not None:
            try:
                self._submit(self._cm.__aexit__(None, None, None))
            except Exception:  # noqa: BLE001
                pass
            self._cm = None
            self._client = None
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        if not self._loop.is_running() and not self._loop.is_closed():
            self._loop.close()

    def _open(self) -> None:
        mcp = require_mcp()
        self._submit(self._aconnect(mcp))

    async def _aconnect(self, mcp: Any) -> None:
        client_cls = getattr(mcp, "Client", None)
        if client_cls is not None and (self._url or self._server is not None):
            target = self._url if self._url is not None else self._server
            cm = client_cls(target)
            self._client = await cm.__aenter__()
            self._cm = cm
            return
        if self._command is not None:
            await self._aconnect_stdio(mcp)
            return
        if self._url is not None:
            await self._aconnect_legacy_http(mcp)
            return
        if self._server is not None and callable(
            getattr(self._server, "call_tool", None)
        ):
            self._client = self._server
            return
        raise TypeError(
            "Installed mcp SDK cannot open this target; pass an initialized "
            "Client / ClientSession with list_tools() and call_tool()"
        )

    async def _aconnect_stdio(self, mcp: Any) -> None:
        params_cls = getattr(mcp, "StdioServerParameters", None)
        stdio_client = None
        session_cls = getattr(mcp, "ClientSession", None)
        try:
            from mcp.client.stdio import StdioServerParameters, stdio_client
        except ImportError:
            stdio_client = getattr(mcp, "stdio_client", None)
            StdioServerParameters = params_cls
        if params_cls is None:
            params_cls = StdioServerParameters
        if session_cls is None:
            try:
                from mcp import ClientSession

                session_cls = ClientSession
            except ImportError as exc:
                raise ImportError(
                    "The installed mcp SDK does not expose ClientSession"
                ) from exc
        if stdio_client is None or params_cls is None:
            raise ImportError(
                "The installed mcp SDK does not expose stdio client helpers"
            )
        client_cls = getattr(mcp, "Client", None)
        params = params_cls(command=self._command, args=self._args, env=self._env or None)
        if client_cls is not None:
            cm = client_cls(params)
            self._client = await cm.__aenter__()
            self._cm = cm
            return
        transport = stdio_client(params)
        streams = await transport.__aenter__()
        session = session_cls(streams[0], streams[1])
        entered = await session.__aenter__()
        initialize = getattr(entered, "initialize", None)
        if callable(initialize):
            result = initialize()
            if inspect.isawaitable(result):
                await result
        self._client = entered

        async def _close() -> None:
            await session.__aexit__(None, None, None)
            await transport.__aexit__(None, None, None)

        class _Closer:
            async def __aexit__(self, *args: Any) -> None:
                await _close()

        self._cm = _Closer()

    async def _aconnect_legacy_http(self, mcp: Any) -> None:
        raise TypeError(
            "Connecting to an MCP HTTP URL requires mcp.Client from the "
            "official SDK v2, or pass an initialized ClientSession"
        )

    def _require_client(self) -> Any:
        if self._client is None:
            raise RuntimeError("MCP SDK client is not connected")
        return self._client

    def _submit(self, value: Any) -> Any:
        if not inspect.isawaitable(value):
            return value
        future = asyncio.run_coroutine_threadsafe(value, self._loop)
        return future.result()


def wrap_sdk_client(target: Any) -> Any:
    """Wrap an SDK session/client when it is not already duck-typed sync."""
    if target is None:
        return target
    if isinstance(target, (SdkMcpClient, ConnectedSdkClient)):
        return target
    list_tools = getattr(target, "list_tools", None)
    call_tool = getattr(target, "call_tool", None)
    if callable(list_tools) and callable(call_tool):
        return SdkMcpClient(target)
    return target
