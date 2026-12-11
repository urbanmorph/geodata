export type Scope = 'admin' | 'edit' | 'view';
export declare const TOKEN_PREFIX: Readonly<Record<Scope, string>>;
export declare function scopeOfToken(token: unknown): Scope | null;
export declare function atLeastScope(have: string | null | undefined, need: Scope): boolean;
