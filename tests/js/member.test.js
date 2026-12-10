import { spawnSync } from "node:child_process";
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import contract from "../../js/contract.json" with { type: "json" };
import { DeclarationError, validateDeclaration } from "../../js/declaration.js";
import { healthHandler, memberHandler, securityHeaders } from "../../js/member.js";
import { fixtureApp } from "./member-fixture.js";
import { EXAMPLE_DECLARATION, scratch, withoutLine, writeDeclaration } from "./helpers.js";

const FIXTURE = fileURLToPath(new URL("./member-fixture.js", import.meta.url));
let directory;
let saved;

beforeEach(() => {
  directory = scratch();
  saved = { ...process.env };
  process.env[contract.PORT_ENV] = "8520";
  process.env[contract.REVISION_ENV] = "rev-1";
  process.env[contract.STATE_DIR_ENV] = join(directory, "state");
});

afterEach(() => {
  for (const key of Object.keys(process.env)) if (!(key in saved)) delete process.env[key];
  Object.assign(process.env, saved);
  rmSync(directory, { recursive: true, force: true });
});

async function serve(handler) {
  const server = createServer(handler);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  return { base, close: () => new Promise((resolve) => server.close(resolve)) };
}

function expectSecurityHeaders(response) {
  for (const [name, value] of Object.entries(contract.SECURITY_HEADERS)) {
    expect(response.headers.get(name), `${response.url} ${name}`).toBe(value);
  }
}

describe("Node member headers", () => {
  it("should carry the WA-5 headers on a page, the API, a 404, a forced error and an own Cache-Control", async () => {
    const app = await serve(fixtureApp({ declaration: writeDeclaration(directory) }));
    try {
      const statuses = {};
      for (const path of ["/", "/api/state", "/healthz", "/missing", "/boom", "/boom-async", "/own-cache"]) {
        const response = await fetch(`${app.base}${path}`);
        statuses[path] = response.status;
        expectSecurityHeaders(response);
      }
      expect(statuses).toEqual({
        "/": 200,
        "/api/state": 200,
        "/healthz": 200,
        "/missing": 404,
        "/boom": 500,
        "/boom-async": 500,
        "/own-cache": 200,
      });
    } finally {
      await app.close();
    }
  });

  it("should answer a forced error with 500 and the headers, not the thrown text", async () => {
    const app = await serve(fixtureApp({ declaration: writeDeclaration(directory) }));
    try {
      const response = await fetch(`${app.base}/boom`);
      expect(response.status).toBe(500);
      expect(await response.text()).toBe("internal server error\n");
      expectSecurityHeaders(response);
    } finally {
      await app.close();
    }
  });

  it("should throw naming an unknown response kind", () => {
    expect(() => securityHeaders("weird")).toThrow(/unknown response kind "weird"/);
    expect(securityHeaders("api")).toEqual(contract.SECURITY_HEADERS);
  });

  it("should match the Python contract's header values", () => {
    expect(contract.SECURITY_HEADERS["Content-Security-Policy"]).toContain("frame-ancestors 'self'");
    expect(Object.keys(contract.SECURITY_HEADERS)).toEqual([
      "Cache-Control",
      "Content-Security-Policy",
      "Referrer-Policy",
      "X-Content-Type-Options",
    ]);
  });
});

describe("Node health handler", () => {
  it("should answer WA-6's body when every declared dependency is up", async () => {
    const marker = join(directory, "pr-cache.up");
    writeFileSync(marker, "");
    const app = await serve(fixtureApp({ declaration: writeDeclaration(directory), dependencyFile: marker }));
    try {
      const response = await fetch(`${app.base}/healthz`);
      expect(response.status).toBe(200);
      expect(response.headers.get("content-type")).toMatch(/^application\/json/);
      expect(await response.json()).toEqual({ app: "fleet-ops", revision: "rev-1", status: "ok" });
    } finally {
      await app.close();
    }
  });

  it("should answer 503 degraded naming a declared dependency that is down", async () => {
    const app = await serve(
      fixtureApp({ declaration: writeDeclaration(directory), dependencyFile: join(directory, "absent") }),
    );
    try {
      const response = await fetch(`${app.base}/healthz`);
      expect(response.status).toBe(503);
      expect(await response.json()).toEqual({
        app: "fleet-ops",
        revision: "rev-1",
        status: "degraded",
        down: ["pr-cache"],
      });
    } finally {
      await app.close();
    }
  });

  it("should treat a dependency check that throws as down", async () => {
    const handler = healthHandler(writeDeclaration(directory), {
      dependencyChecks: {
        "pr-cache": () => {
          throw new Error("cache unreachable");
        },
      },
    });
    const app = await serve(handler);
    try {
      const response = await fetch(`${app.base}/healthz`);
      expect(response.status).toBe(503);
      expect((await response.json()).down).toEqual(["pr-cache"]);
    } finally {
      await app.close();
    }
  });

  it("should throw naming id when the declaration lacks it", () => {
    const path = writeDeclaration(directory, withoutLine(EXAMPLE_DECLARATION, "id"));
    expect(() => healthHandler(path)).toThrow(DeclarationError);
    expect(() => healthHandler(path)).toThrow(/^id: is required$/);
  });

  it("should throw naming a checked dependency the declaration does not list", () => {
    expect(() =>
      healthHandler(writeDeclaration(directory), { dependencyChecks: { other: () => true } }),
    ).toThrow(/^dependencies: "other" is checked but not declared$/);
  });
});

describe("Node member handler", () => {
  it("should serve the stored receipts unprefixed and write the pid file", async () => {
    const state = process.env[contract.STATE_DIR_ENV];
    const handler = memberHandler(writeDeclaration(directory), () => {});
    writeFileSync(join(state, "repo-receipt.json"), '{"kind":"repo"}');
    const app = await serve(handler);
    try {
      const response = await fetch(`${app.base}${contract.RECEIPTS_ROUTE}`);
      expect(response.status).toBe(200);
      expect(await response.json()).toEqual({ repo: { kind: "repo" } });
      expect(readFileSync(join(state, "app.pid"), "utf8")).toBe(`${process.pid}\n`);
    } finally {
      await app.close();
    }
  });

  it("should throw naming the port variable when it is unset", () => {
    delete process.env[contract.PORT_ENV];
    expect(() => memberHandler(writeDeclaration(directory), () => {})).toThrow(/^TAILNET_APP_PORT: is not set/);
  });

  it("should refuse a non-loopback bind, naming it, and open no listener", () => {
    const declaration = writeDeclaration(directory);
    const refused = spawnSync(process.execPath, [FIXTURE], {
      env: { ...process.env, FIXTURE_DECLARATION: declaration, [contract.HOST_ENV]: "0.0.0.0" },
      encoding: "utf8",
      timeout: 60000,
    });
    expect(refused.status).toBe(2);
    expect(refused.stderr).toContain("refusing to bind non-loopback address 0.0.0.0");
    expect(refused.stdout).not.toContain("listening");
  });
});

describe("declaration validation", () => {
  it("should accept the standard's example and apply the defaults", () => {
    const parsed = validateDeclaration({
      id: "fleet-ops",
      title: "Fleet operations",
      short_name: "Fleet ops",
      health: "/healthz",
      theme_color: "#0f172a",
      background_color: "#0f172a",
      start: ["uv", "run", "fleet-ops", "serve"],
    });
    expect(parsed.poll_interval_seconds).toBe(30);
    expect(parsed.max_backoff_seconds).toBe(300);
    expect(parsed.dependencies).toEqual([]);
  });

  it.each([
    ["port", 8520, /^port: is not a declaration key$/],
    ["title", "app.example." + "ts.net", /^title: /],
    ["start", ["/usr/bin/x"], /^start: entry/],
    ["theme_color", "red", /^theme_color: must be #rrggbb$/],
    ["poll_interval_seconds", 4, /^poll_interval_seconds: must be an integer from 5 to 3600$/],
    ["dependencies", ["a/b"], /^dependencies: /],
  ])("should reject %s = %j naming the key", (key, value, message) => {
    const data = {
      id: "fleet-ops",
      title: "Fleet operations",
      short_name: "Fleet ops",
      health: "/healthz",
      theme_color: "#0f172a",
      background_color: "#0f172a",
      start: ["uv", "run"],
      [key]: value,
    };
    expect(() => validateDeclaration(data)).toThrow(message);
  });
});
