import { readFileSync, writeFileSync } from "node:fs";
import contract from "./contract.json" with { type: "json" };

export const CLAUSES_META = "tailnetAppKitClauses";

export function clauses(...ids) {
  return { meta: { [CLAUSES_META]: ids } };
}

function readReport(path) {
  try {
    return JSON.parse(readFileSync(path, "utf8"));
  } catch {
    return {};
  }
}

export default class TailnetAppKitReporter {
  onTestRunEnd(testModules) {
    const target = process.env[contract.REPORT_ENV];
    if (!target) return;
    const results = {};
    for (const testModule of testModules) {
      for (const testCase of testModule.children.allTests()) {
        const passed = testCase.result().state === "passed";
        const detail = `${testModule.relativeModuleId} > ${testCase.fullName}`;
        for (const id of testCase.meta()[CLAUSES_META] ?? []) {
          if (!(id in contract.CLAUSE_KINDS) || results[id]?.result === "fail") continue;
          results[id] = { result: passed ? "pass" : "fail", detail };
        }
      }
    }
    const merged = readReport(target);
    for (const [id, result] of Object.entries(results)) {
      if (merged[id]?.result !== "fail") merged[id] = result;
    }
    writeFileSync(target, `${JSON.stringify(merged, null, 2)}\n`, "utf8");
  }
}
