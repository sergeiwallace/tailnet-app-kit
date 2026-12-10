import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { isIP } from "node:net";
import { join } from "node:path";
import contract from "./contract.json" with { type: "json" };
import { DeclarationError, asDeclaration } from "./declaration.js";

const SECURITY_NAMES = new Set(Object.keys(contract.SECURITY_HEADERS).map((name) => name.toLowerCase()));

export function securityHeaders(kind) {
  if (!contract.RESPONSE_KINDS.includes(kind)) {
    throw new Error(`unknown response kind ${JSON.stringify(kind)}; known kinds: ${contract.RESPONSE_KINDS.join(", ")}`);
  }
  return { ...contract.SECURITY_HEADERS };
}

function withoutSecurityHeaders(headers) {
  if (Array.isArray(headers)) {
    const kept = [];
    for (let index = 0; index < headers.length; index += 2) {
      if (!SECURITY_NAMES.has(String(headers[index]).toLowerCase())) kept.push(headers[index], headers[index + 1]);
    }
    return kept;
  }
  return Object.fromEntries(Object.entries(headers).filter(([name]) => !SECURITY_NAMES.has(name.toLowerCase())));
}

export function enforceSecurityHeaders(response, kind = "html") {
  const headers = securityHeaders(kind);
  const writeHead = response.writeHead;
  response.writeHead = function (status, ...rest) {
    const last = rest.length - 1;
    if (last >= 0 && rest[last] && typeof rest[last] === "object") rest[last] = withoutSecurityHeaders(rest[last]);
    for (const [name, value] of Object.entries(headers)) this.setHeader(name, value);
    return writeHead.call(this, status, ...rest);
  };
  return response;
}

function currentRevision() {
  const fromEnv = process.env[contract.REVISION_ENV];
  if (fromEnv) return fromEnv;
  try {
    return execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8", timeout: 10000 }).trim() || "unknown";
  } catch {
    return "unknown";
  }
}

function sendJson(request, response, status, body) {
  const text = JSON.stringify(body);
  response.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "content-length": Buffer.byteLength(text),
  });
  response.end(request.method === "HEAD" ? undefined : text);
}

export function healthHandler(declaration, { revision, dependencyChecks = {} } = {}) {
  const parsed = asDeclaration(declaration);
  const unknown = Object.keys(dependencyChecks)
    .filter((name) => !parsed.dependencies.includes(name))
    .sort();
  if (unknown.length) {
    throw new DeclarationError("dependencies", `${JSON.stringify(unknown[0])} is checked but not declared`);
  }
  const rev = revision ?? currentRevision();
  return async function healthz(request, response) {
    const down = [];
    for (const name of parsed.dependencies) {
      const check = dependencyChecks[name];
      let healthy = true;
      if (check) {
        try {
          healthy = Boolean(await check());
        } catch {
          healthy = false;
        }
      }
      if (!healthy) down.push(name);
    }
    const body = { app: parsed.id, revision: rev, status: down.length ? "degraded" : "ok" };
    if (down.length) body.down = down;
    enforceSecurityHeaders(response, "api");
    sendJson(request, response, down.length ? 503 : 200, body);
  };
}

function readReceipts(stateDir) {
  const found = {};
  if (!stateDir) return found;
  for (const kind of ["repo", "host"]) {
    try {
      found[kind] = JSON.parse(readFileSync(join(stateDir, `${kind}-receipt.json`), "utf8"));
    } catch {
      continue;
    }
  }
  return found;
}

export function memberHandler(declaration, handler, { revision, dependencyChecks } = {}) {
  const parsed = asDeclaration(declaration);
  if (!process.env[contract.PORT_ENV]) {
    throw new DeclarationError(contract.PORT_ENV, "is not set; the host binding passes the port");
  }
  const stateDir = process.env[contract.STATE_DIR_ENV] || null;
  const healthz = healthHandler(parsed, { revision, dependencyChecks });
  if (stateDir) {
    mkdirSync(stateDir, { recursive: true });
    writeFileSync(join(stateDir, "app.pid"), `${process.pid}\n`);
  }
  return async function member(request, response) {
    enforceSecurityHeaders(response);
    const path = new URL(request.url ?? "/", "http://member.invalid").pathname;
    try {
      if (path === contract.HEALTH_PATH) return await healthz(request, response);
      if (path === contract.RECEIPTS_ROUTE) return sendJson(request, response, 200, readReceipts(stateDir));
      return await handler(request, response);
    } catch (error) {
      if (response.headersSent) {
        response.destroy(error);
        return undefined;
      }
      response.writeHead(500, { "content-type": "text/plain; charset=utf-8" });
      response.end("internal server error\n");
      return undefined;
    }
  };
}

function isLoopback(host) {
  if (isIP(host) === 4) return host.split(".")[0] === "127";
  if (isIP(host) === 6) return host === "::1";
  return false;
}

export function listenMember(server, { host } = {}) {
  const bind = host ?? process.env[contract.HOST_ENV] ?? "127.0.0.1";
  if (!isLoopback(bind)) {
    console.error(`tailnet-app-kit: refusing to bind non-loopback address ${bind}`);
    process.exit(2);
  }
  const port = process.env[contract.PORT_ENV] ?? "";
  if (!/^\d+$/.test(port)) {
    console.error(`tailnet-app-kit: ${contract.PORT_ENV} is not set to a port`);
    process.exit(2);
  }
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(Number(port), bind, () => resolve(server));
  });
}
