export declare const ICON_SOURCE: "app.svg";
export declare const ICON_FILES: readonly string[];
export declare function generateIcons(iconsDir: string, outDir?: string): Promise<string[]>;
export declare function checkIcons(iconsDir: string): Promise<string[]>;
