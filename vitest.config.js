import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["tests/js/**/*.test.js"],
    execArgv: ["--experimental-eventsource"],
    testTimeout: 120000,
    hookTimeout: 120000,
  },
});
