import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { generateIcons } from "../../js/icons.js";
import { ICON_SVG, writeDeclaration } from "./helpers.js";

const PRESET = fileURLToPath(new URL("../../js/vite.js", import.meta.url));

export const MAIN = "document.body.dataset.booted = 'yes';\n";
export const REGISTERING_MAIN = "navigator.serviceWorker.register('sw.js');\n";

export async function writeFrontend(
  directory,
  { declaration, main = MAIN, icons = true, extraPlugins = "" } = {},
) {
  writeDeclaration(directory, declaration);
  mkdirSync(join(directory, "src"), { recursive: true });
  writeFileSync(
    join(directory, "index.html"),
    '<!doctype html><html><head><title>fixture</title></head><body><a href="./deep/">deep</a><script type="module" src="./src/main.js"></script></body></html>\n',
  );
  writeFileSync(join(directory, "src", "main.js"), main);
  writeFileSync(
    join(directory, "vite.config.mjs"),
    `import { memberConfig } from ${JSON.stringify(PRESET)};\n` +
      `const config = memberConfig({ root: ${JSON.stringify(directory)} });\n` +
      `config.plugins.push(${extraPlugins});\n` +
      "config.logLevel = 'silent';\n" +
      "export default config;\n",
  );
  if (icons) {
    mkdirSync(join(directory, "icons"), { recursive: true });
    writeFileSync(join(directory, "icons", "app.svg"), ICON_SVG);
    await generateIcons(join(directory, "icons"));
  }
  return directory;
}

export async function buildFrontend(directory) {
  const { build } = await import("vite");
  await build({ root: directory, configFile: join(directory, "vite.config.mjs"), logLevel: "silent" });
  return join(directory, "dist");
}
