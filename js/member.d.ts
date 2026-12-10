import type { IncomingMessage, Server, ServerResponse } from "node:http";
import type { DeclarationSource } from "./declaration.js";

export type ResponseKind = "html" | "api" | "asset" | "error";
export type Handler = (request: IncomingMessage, response: ServerResponse) => unknown;

export interface HealthOptions {
  revision?: string;
  dependencyChecks?: Record<string, () => boolean | Promise<boolean>>;
}

export declare function securityHeaders(kind: ResponseKind): Record<string, string>;
export declare function enforceSecurityHeaders(response: ServerResponse, kind?: ResponseKind): ServerResponse;
export declare function healthHandler(declaration: DeclarationSource, options?: HealthOptions): Handler;
export declare function memberHandler(declaration: DeclarationSource, handler: Handler, options?: HealthOptions): Handler;
export declare function listenMember<S extends Server>(server: S, options?: { host?: string }): Promise<S>;
