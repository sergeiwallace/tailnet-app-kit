#!/usr/bin/env node
import { resolve } from "node:path";
import { parseArgs } from "node:util";
import { checkIcons, generateIcons } from "./icons.js";

async function main(argv) {
  let options;
  try {
    ({ values: options } = parseArgs({
      args: argv,
      options: { check: { type: "boolean", default: false }, dir: { type: "string", default: "." } },
    }));
  } catch (error) {
    console.error(`tailnet-app-kit icons: ${error.message}`);
    return 2;
  }
  const iconsDir = resolve(options.dir, "icons");
  try {
    if (options.check) {
      const problems = await checkIcons(iconsDir);
      for (const problem of problems) console.error(`icons --check: ${problem}`);
      if (problems.length) return 1;
      console.log(`icons --check: ${iconsDir} matches a fresh generation`);
      return 0;
    }
    for (const name of await generateIcons(iconsDir)) console.log(`wrote ${resolve(iconsDir, name)}`);
    return 0;
  } catch (error) {
    console.error(`tailnet-app-kit icons: ${error.message}`);
    return 2;
  }
}

process.exitCode = await main(process.argv.slice(2));
