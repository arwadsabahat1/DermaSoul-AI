export type CatalogQuery = Record<string, string | number | boolean | undefined>;
export type CatalogPage<T> = {
  items: T[];
  total: number;
  limit: number;
  offset: number;
  facets?: Record<string, string[]>;
};

/** Accept the bounded legacy array while frontend/backend releases are rolled out. */
export function catalogPage<T>(data: CatalogPage<T> | T[], query: CatalogQuery): CatalogPage<T> {
  return Array.isArray(data)
    ? { items: data, total: data.length, limit: Number(query.limit ?? 24), offset: Number(query.offset ?? 0) }
    : data;
}
