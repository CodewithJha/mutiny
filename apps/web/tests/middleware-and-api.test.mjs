import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const testDirectory = path.dirname(fileURLToPath(import.meta.url));

function loadTypeScript(relativePath, { dependencies = {}, env = {}, fetch, globals = {} } = {}) {
  const source = readFileSync(path.join(testDirectory, "..", relativePath), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      esModuleInterop: true,
    },
  });
  const exports = {};
  vm.runInNewContext(
    outputText,
    {
      ...globals,
      exports,
      Headers,
      URLSearchParams,
      process: { env },
      require(name) {
        assert.ok(Object.hasOwn(dependencies, name), `Unexpected import: ${name}`);
        return dependencies[name];
      },
      fetch:
        fetch ??
        (() => {
          assert.fail("Unexpected network request");
        }),
    },
    { timeout: 1000 }
  );
  return exports;
}

function makeNextServerStub() {
  return {
    NextResponse: {
      next(init) {
        return { kind: "next", init };
      },
    },
  };
}

test("middleware injects trimmed Authorization bearer header for /api/* when MUTINY_API_TOKEN is set", () => {
  const { middleware } = loadTypeScript("src/middleware.ts", {
    dependencies: { "next/server": makeNextServerStub() },
    env: { MUTINY_API_TOKEN: "  secret-token-123  " },
  });

  const res = middleware({
    nextUrl: { pathname: "/api/campaigns" },
    headers: new Headers({ "x-custom": "keep-me" }),
  });

  assert.equal(res.init.request.headers.get("Authorization"), "Bearer secret-token-123");
  assert.equal(res.init.request.headers.get("x-custom"), "keep-me");
});

test("middleware skips Authorization injection when token is missing, blank, or path is outside /api/", () => {
  const cases = [
    { env: {}, pathname: "/api/campaigns" },
    { env: { MUTINY_API_TOKEN: "   " }, pathname: "/api/campaigns" },
    { env: { MUTINY_API_TOKEN: "secret-token-123" }, pathname: "/policies" },
  ];

  for (const { env, pathname } of cases) {
    const { middleware } = loadTypeScript("src/middleware.ts", {
      dependencies: { "next/server": makeNextServerStub() },
      env,
    });
    const res = middleware({
      nextUrl: { pathname },
      headers: new Headers(),
    });
    assert.equal(res.init, undefined, `expected passthrough for ${pathname}`);
  }
});

function mockResponse(status, statusText, body, isJson = true) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText,
    async json() {
      if (!isJson) throw new SyntaxError("Unexpected token");
      return body;
    },
  };
}

test("api.ts parses structured error bodies including 410 and FastAPI detail", async () => {
  const cases = [
    {
      name: "410 with error.code and error.message prefers message",
      response: mockResponse(410, "Gone", {
        error: { code: "POLICY_API_REMOVED", message: "Policies are managed locally." },
      }),
      expected: "Policies are managed locally.",
    },
    {
      name: "error.code fallback when error.message is blank",
      response: mockResponse(403, "Forbidden", {
        error: { code: "HOSTED_AUTH_REQUIRED", message: "   " },
      }),
      expected: "HOSTED_AUTH_REQUIRED",
    },
    {
      name: "FastAPI string detail",
      response: mockResponse(404, "Not Found", { detail: "Campaign not found" }),
      expected: "Campaign not found",
    },
    {
      name: "FastAPI object detail message",
      response: mockResponse(422, "Unprocessable Entity", {
        detail: { message: "Invalid population_size" },
      }),
      expected: "Invalid population_size",
    },
    {
      name: "non-JSON body falls back to statusText",
      response: mockResponse(502, "Bad Gateway", null, false),
      expected: "Bad Gateway",
    },
    {
      name: "non-JSON body without statusText falls back to HTTP status",
      response: mockResponse(500, "", null, false),
      expected: "HTTP 500",
    },
  ];

  for (const { name, response, expected } of cases) {
    const { mutinyApi } = loadTypeScript("src/lib/api.ts", {
      fetch: async () => response,
    });
    await assert.rejects(
      () => mutinyApi.health(),
      (err) => Boolean(err) && err.message === expected,
      name
    );
  }
});

test("api.ts surfaces helpful error when fetch rejects", async () => {
  const { mutinyApi } = loadTypeScript("src/lib/api.ts", {
    fetch: async () => {
      throw new TypeError("fetch failed");
    },
  });
  await assert.rejects(
    () => mutinyApi.health(),
    /Cannot reach API \(\/api\/health\): .*fetch failed/
  );
});

function watchWithFakes(status) {
  const campaign = { status };
  const streams = [];
  const timers = new Map();
  const seen = { events: [], errors: [], refreshes: 0 };
  class EventSource {
    static CLOSED = 2;
    readyState = 1;
    constructor(url) {
      this.url = url;
      streams.push(this);
    }
    close() {
      this.readyState = EventSource.CLOSED;
    }
    // Like a browser, it gives an event without an id the id of the one before.
    lastEventId = "";
    send(data) {
      if (data.id) this.lastEventId = String(data.id);
      this.onmessage({ data: JSON.stringify(data), lastEventId: this.lastEventId });
    }
    // The server ended the stream: a browser reports it and connects again.
    end() {
      this.readyState = 0;
      this.onerror();
    }
  }
  const { isFinishedCampaign } = loadTypeScript("src/lib/campaigns.ts");
  const { watchCampaign } = loadTypeScript("src/lib/api.ts", {
    globals: {
      EventSource,
      setInterval(run) {
        timers.set(timers.size + 1, run);
        return timers.size;
      },
      clearInterval: (id) => timers.delete(id),
    },
  });
  const stop = watchCampaign("c1", {
    afterId: 0,
    isFinished: () => isFinishedCampaign(campaign),
    onEvent: (ev) => seen.events.push(ev.type),
    onError: (message) => seen.errors.push(message),
    refresh: () => (seen.refreshes += 1),
  });
  const tick = () => [...timers.values()].forEach((run) => run());
  return { campaign, stream: streams[0], timers, seen, stop, tick };
}

test("a finished campaign is replayed once, then its stream and polling stop", () => {
  for (const status of ["completed", "violation", "failed"]) {
    const { stream, timers, seen, tick } = watchWithFakes(status);
    stream.send({ id: 1, type: "campaign.started" });
    // A connection lost halfway through the replay is opened again.
    stream.end();
    assert.notEqual(stream.readyState, 2);
    stream.send({ id: 1, type: "campaign.started" });
    stream.send({ id: 2, type: "campaign.completed" });
    stream.send({ type: "ready" });
    stream.end();
    assert.equal(stream.readyState, 2);
    assert.deepEqual(seen.events, ["campaign.started", "campaign.completed"]);
    assert.deepEqual(seen.errors, []);

    tick();
    tick();
    assert.equal(seen.refreshes, 1);
    assert.equal(timers.size, 0);
  }
});

test("a running campaign keeps its stream and polling until it finishes", () => {
  for (const status of ["created", "running"]) {
    const { campaign, stream, timers, seen, stop, tick } = watchWithFakes(status);
    stream.send({ type: "ready" });
    stream.end();
    tick();
    tick();
    assert.notEqual(stream.readyState, 2);
    assert.equal(seen.refreshes, 2);

    campaign.status = "completed";
    tick();
    stream.end();
    assert.equal(seen.refreshes, 3);
    assert.equal(timers.size, 0);
    assert.equal(stream.readyState, 2);

    stop();
  }
});

test("leaving the page stops a running campaign's stream and polling", () => {
  const { stream, timers, stop } = watchWithFakes("running");
  stop();
  assert.equal(stream.readyState, 2);
  assert.equal(timers.size, 0);
});
