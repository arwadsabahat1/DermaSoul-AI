import { useEffect, useState } from "react";
import type { CatalogPage, CatalogQuery } from "../api/catalog";
import { getApiErrorMessage } from "../lib/errors";

export function useCatalog<T>(fetchPage: (query: CatalogQuery, signal?: AbortSignal) => Promise<CatalogPage<T>>, query: CatalogQuery = {}) {
  const key = JSON.stringify(query);
  const [paging, setPaging] = useState({ key, offset: 0 });
  const offset = paging.key === key ? paging.offset : 0;
  const [revision, setRevision] = useState(0);
  const [items, setItems] = useState<T[]>([]);
  const [total, setTotal] = useState(0);
  const [facets, setFacets] = useState<Record<string, string[]>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const limit = 24;
  useEffect(() => {
    const controller = new AbortController();
    setPaging(current => current.key === key ? current : { key, offset: 0 });
    setLoading(true); setError(null); setItems([]);
    // Debounce filtering; cancelled pages cannot overwrite a newer query or account.
    const timer = window.setTimeout(() => {
      void fetchPage({ ...JSON.parse(key), offset, limit }, controller.signal).then(page => {
        if (controller.signal.aborted) return;
        if (offset > 0 && offset >= page.total) {
          setPaging({ key, offset: Math.max(0, Math.floor((page.total - 1) / limit) * limit) });
          return;
        }
        setItems(page.items); setTotal(page.total); setFacets(page.facets ?? {});
      }).catch(failure => {
        if (!controller.signal.aborted) setError(getApiErrorMessage(failure));
      }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 200);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [fetchPage, key, offset, revision]);
  return { items, total, facets, loading, error, offset, limit,
    setOffset: (value: number) => setPaging({ key, offset: value }),
    reload: () => setRevision(value => value + 1) };
}
