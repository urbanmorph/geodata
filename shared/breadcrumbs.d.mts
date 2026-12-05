/** [name, path] below Home; the current page last. */
export type Trail = Array<[string, string]>;
export type BreadcrumbList = {
  '@type': 'BreadcrumbList';
  itemListElement: Array<{ '@type': 'ListItem'; position: number; name: string; item: string }>;
};
export declare function breadcrumbList(trail: Trail): BreadcrumbList;
export declare function trailOf(structuredData: unknown): Trail;
export declare function breadcrumbsHtml(trail: Trail, opts?: { className?: string }): string;
export declare function layerTrail(layer: { id: string; category?: string | null }, title: string, categories?: Record<string, string>): Trail;
