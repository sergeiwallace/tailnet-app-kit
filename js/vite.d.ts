import type { Plugin, UserConfig } from "vite";
import type { DeclarationSource } from "./declaration.js";

export declare const MANIFEST_FILE: "manifest.webmanifest";

export interface MemberConfigOptions {
  declaration?: DeclarationSource;
  root?: string;
  iconsDir?: string;
  apiPort?: number;
}

export declare function manifestFor(declaration: DeclarationSource): Record<string, unknown>;
export declare function memberPlugin(declaration: DeclarationSource, options?: { iconsDir?: string }): Plugin;
export declare function memberConfig(options?: MemberConfigOptions): UserConfig;
