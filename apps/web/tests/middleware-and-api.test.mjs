import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const testDirectory = path.dirname(fileURLToPath(import.meta.url));

function loadTypeScript(relativePath, { dependencies = {}, env = {}, fetch } = {}) {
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
