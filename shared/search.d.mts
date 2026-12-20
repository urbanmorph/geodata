export declare const SEARCH_ALIASES: Record<string, string[]>;
export declare function queryTokens(query: string): string[];
export declare function matchesAll(hay: string, tokens: string[]): boolean;
export declare function expandAliases(text: string): string;
export declare function buildPrimaryHaystack(o: { label?: string; level?: string; tags?: string[]; moreTags?: (string[] | undefined)[] }): string;
export declare function buildBodyHaystack(o: Record<string, unknown>): string;
export declare function searchMatches(entries: { primary: string; body: string }[], query: string): boolean[];
export declare function townWords(index: { layers: string[]; towns: unknown[][] } | null | undefined): Record<string, string>;
