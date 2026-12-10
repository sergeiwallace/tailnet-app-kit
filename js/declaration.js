import { readFileSync } from "node:fs";
import { parse } from "smol-toml";
import contract from "./contract.json" with { type: "json" };

const rules = contract.DECLARATION;
const patterns = Object.fromEntries(
  Object.entries(rules.patterns).map(([name, source]) => [name, new RegExp(source)]),
);
const KEYS = new Set([...rules.required, ...Object.keys(rules.defaults)]);

export class DeclarationError extends Error {
  constructor(key, message) {
    super(`${key}: ${message}`);
    this.name = "DeclarationError";
    this.key = key;
  }
}

function title(key, value) {
  const limit = rules.title_limits[key];
  if (typeof value !== "string" || !value) throw new DeclarationError(key, "must be a non-empty string");
  if (value.length > limit) throw new DeclarationError(key, `must be at most ${limit} characters`);
  if (!patterns.title.test(value)) {
    throw new DeclarationError(key, "may hold only letters, digits, spaces and -,()&");
  }
  return value;
}

function slug(key, value) {
  if (typeof value !== "string" || !patterns.slug.test(value)) {
    throw new DeclarationError(key, `${JSON.stringify(value)} is not a slug matching ${rules.patterns.slug}`);
  }
  return value;
}

export function validateDeclaration(data) {
  if (data === null || typeof data !== "object" || Array.isArray(data)) {
    throw new DeclarationError("webapp.toml", "must be a table");
  }
  if (!("id" in data)) throw new DeclarationError("id", "is required");
  const unknown = Object.keys(data).filter((key) => !KEYS.has(key)).sort();
  if (unknown.length) throw new DeclarationError(unknown[0], "is not a declaration key");
  for (const key of rules.required) {
    if (!(key in data)) throw new DeclarationError(key, "is required");
  }
  const values = { ...rules.defaults, ...data };
  slug("id", values.id);
  title("title", values.title);
  title("short_name", values.short_name);
  if (values.health !== contract.HEALTH_PATH) {
    throw new DeclarationError("health", `must be exactly ${contract.HEALTH_PATH}`);
  }
  for (const key of ["theme_color", "background_color"]) {
    if (typeof values[key] !== "string" || !patterns.colour.test(values[key])) {
      throw new DeclarationError(key, "must be #rrggbb");
    }
  }
  if (!Array.isArray(values.dependencies)) throw new DeclarationError("dependencies", "must be a list");
  for (const entry of values.dependencies) slug("dependencies", entry);
  if (!Array.isArray(values.start) || !values.start.length) {
    throw new DeclarationError("start", "must be a non-empty list");
  }
  for (const entry of values.start) {
    if (typeof entry !== "string" || !patterns.start_entry.test(entry)) {
      throw new DeclarationError("start", `entry ${JSON.stringify(entry)} must match ${rules.patterns.start_entry}`);
    }
  }
  for (const [key, [low, high]] of Object.entries(rules.integer_ranges)) {
    const value = values[key];
    if (!Number.isInteger(value) || value < low || value > high) {
      throw new DeclarationError(key, `must be an integer from ${low} to ${high}`);
    }
  }
  return Object.freeze({ ...values, dependencies: [...values.dependencies], start: [...values.start] });
}

export function loadDeclaration(path) {
  let text;
  try {
    text = readFileSync(path, "utf8");
  } catch (error) {
    throw new DeclarationError("webapp.toml", `cannot read ${path}: ${error.code ?? error.message}`);
  }
  let data;
  try {
    data = parse(text);
  } catch (error) {
    throw new DeclarationError("webapp.toml", `invalid TOML in ${path}: ${error.message}`);
  }
  return validateDeclaration(data);
}

export function asDeclaration(declaration) {
  if (typeof declaration === "string" || declaration instanceof URL) return loadDeclaration(declaration);
  return validateDeclaration(declaration);
}
