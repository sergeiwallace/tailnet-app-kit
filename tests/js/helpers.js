import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const EXAMPLE_DECLARATION = `id = "fleet-ops"
title = "Fleet operations"
short_name = "Fleet ops"
health = "/healthz"
dependencies = ["pr-cache"]
theme_color = "#0f172a"
background_color = "#0f172a"
start = ["node", "server.js"]
health_failures_before_restart = 3
poll_interval_seconds = 30
max_backoff_seconds = 300
`;

export const ICON_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="#0f172a"/><circle cx="32" cy="32" r="16" fill="#38bdf8"/></svg>\n';

export function scratch(prefix = "tak-js-") {
  return mkdtempSync(join(tmpdir(), prefix));
}

export function writeDeclaration(directory, text = EXAMPLE_DECLARATION) {
  mkdirSync(directory, { recursive: true });
  const path = join(directory, "webapp.toml");
  writeFileSync(path, text);
  return path;
}

export function withoutLine(text, key) {
  return text
    .split("\n")
    .filter((line) => !line.startsWith(`${key} =`))
    .join("\n");
}
