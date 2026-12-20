export declare const CITY_ALIASES: Record<string, string>;
export declare function nameKey(s: string): string;
export declare function placeWords(s: string): string[];
export declare function placeKey(words: string[]): string;
export declare const NAME_PARTS: RegExp;
export declare function wardKeys(name: string): string[];
export declare function placeTokens(s: string): string[];
export declare function nameCandidates(tokens: string[], filler: Set<string>, minKey: number, inPlace: boolean): { key: string; loose: boolean }[];
