import { existsSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { listenMember, memberHandler } from "../../js/member.js";

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".webmanifest": "application/manifest+json",
  ".png": "image/png",
  ".ico": "image/x-icon",
  ".svg": "image/svg+xml",
};

export function fixtureApp({ declaration, staticDir, dependencyFile, revision } = {}) {
  const checks = dependencyFile ? { "pr-cache": () => existsSync(dependencyFile) } : {};
  return memberHandler(
    declaration,
    (request, response) => {
      const path = new URL(request.url, "http://fixture.invalid").pathname;
      if (path === "/boom") throw new Error("fixture error");
      if (path === "/boom-async") return Promise.reject(new Error("fixture async error"));
      if (path === "/own-cache") {
        response.writeHead(200, { "Cache-Control": "max-age=60", "content-type": "text/plain" });
        response.end("own cache\n");
        return undefined;
      }
      if (path === "/api/state") {
        response.writeHead(200, { "content-type": "application/json" });
        response.end('{"value":1}');
        return undefined;
      }
      const page = path === "/" || (path.endsWith("/") && !extname(path.slice(0, -1)));
      const file = staticDir ? join(staticDir, normalize(page ? "/index.html" : path)) : null;
      if (file && file.startsWith(staticDir) && existsSync(file) && statSync(file).isFile()) {
        response.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" });
        response.end(readFileSync(file));
        return undefined;
      }
      if (path === "/" && !staticDir) {
        response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
        response.end("<!doctype html><title>fixture</title><p>fixture app</p>");
        return undefined;
      }
      response.writeHead(404, { "content-type": "text/plain; charset=utf-8" });
      response.end("not found\n");
      return undefined;
    },
    { revision, dependencyChecks: checks },
  );
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const server = createServer(
    fixtureApp({
      declaration: process.env.FIXTURE_DECLARATION,
      staticDir: process.env.FIXTURE_STATIC,
      dependencyFile: process.env.FIXTURE_DEPENDENCY_FILE,
    }),
  );
  await listenMember(server);
  console.log(`listening ${server.address().port}`);
}
