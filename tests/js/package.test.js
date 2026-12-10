import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const root = fileURLToPath(new URL("../../", import.meta.url));
const manifest = JSON.parse(readFileSync(`${root}package.json`, "utf8"));

describe("@tailnet-app-kit/core exports", () => {
  it.each(Object.entries(manifest.exports).filter(([, target]) => typeof target === "object"))(
    "should import %s by its package name and ship its types",
    async (subpath, target) => {
      expect(existsSync(`${root}${target.types}`), target.types).toBe(true);
      const module = await import(`@tailnet-app-kit/core${subpath.slice(1)}`);
      expect(Object.keys(module).length).toBeGreaterThan(0);
    },
  );

  it("should ship the icons bin inside the published files", () => {
    expect(manifest.bin["tailnet-app-kit-icons"]).toBe("./js/icons-cli.js");
    expect(manifest.files).toEqual(["js"]);
    expect(readFileSync(`${root}js/icons-cli.js`, "utf8").startsWith("#!/usr/bin/env node\n")).toBe(true);
  });
});
