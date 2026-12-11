export declare const LICENCE_URLS: Readonly<Record<string, string>>;
export interface Licence { id: string; name: string; url: string; requiresAttribution: boolean }
export declare const OPEN_LICENCES: readonly Licence[];
export declare function isOpenLicence(id: unknown): boolean;
export declare function licenceUrl(id: string | null | undefined): string | undefined;
export declare function isNonCommercial(id: string | null | undefined): boolean;
export declare const NC_LABEL: string;
export declare const OPEN_DATA_NOTE: string;
export declare const NC_NOTICE: string;
export declare function layerIsNonCommercial(layer: { licence?: string | null; non_commercial?: boolean } | null | undefined): boolean;
export declare function licenceBadgeHtml(licence: string, nonCommercial?: boolean): string;
