import type { TestOptions } from "vitest";
import type { Reporter } from "vitest/node";

export declare const CLAUSES_META: "tailnetAppKitClauses";
export declare function clauses(...ids: string[]): Pick<TestOptions, "meta">;
export default class TailnetAppKitReporter implements Reporter {
  onTestRunEnd: NonNullable<Reporter["onTestRunEnd"]>;
}
