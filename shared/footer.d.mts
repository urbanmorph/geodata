export type FooterGroup = { title: string; links: Array<[string, string]> };
export declare const FOOTER_GROUPS: FooterGroup[];
export declare function footerLinksHtml(opts?: { absolute?: boolean }): string;
export declare function footerHtml(opts?: { note?: string }): string;
