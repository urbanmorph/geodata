export declare function escapeHtml(s: unknown): string;
export declare function unescapeHtml(s: unknown): string;
export declare function ldJsonScript(obj: unknown): string;
export declare function fmtBytes(n: number | null | undefined): string;
export declare function fmtInt(n: number | null | undefined): string;
export declare function fmtCount(n: number): string;
export declare function fmtDate(iso: string): string;
export declare function plural(n: number, word: string, many?: string): string;
export declare function relativeTime(then: number | string | Date, now?: number | Date): string;
