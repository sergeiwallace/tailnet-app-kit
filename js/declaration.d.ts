export interface Declaration {
  readonly id: string;
  readonly title: string;
  readonly short_name: string;
  readonly health: "/healthz";
  readonly theme_color: string;
  readonly background_color: string;
  readonly start: readonly string[];
  readonly dependencies: readonly string[];
  readonly health_failures_before_restart: number;
  readonly poll_interval_seconds: number;
  readonly max_backoff_seconds: number;
}

export type DeclarationSource = string | URL | Record<string, unknown>;

export declare class DeclarationError extends Error {
  readonly key: string;
  constructor(key: string, message: string);
}

export declare function validateDeclaration(data: Record<string, unknown>): Declaration;
export declare function loadDeclaration(path: string | URL): Declaration;
export declare function asDeclaration(declaration: DeclarationSource): Declaration;
