import { Button } from "./Button";

export function CatalogPager({ offset, limit, total, loading, onPageChange }: {
  offset: number; limit: number; total: number; loading: boolean; onPageChange: (offset: number) => void;
}) {
  return <nav aria-label="Catalog pages" className="flex flex-wrap items-center justify-between gap-3 py-3">
    <p className="text-sm text-forest-900/80" role="status">{loading ? "Loading results…" : total ? `${offset + 1}–${Math.min(offset + limit, total)} of ${total} results` : "0 results"}</p>
    {total > limit ? <div className="flex gap-2">
      <Button type="button" variant="secondary" disabled={loading || offset === 0} onClick={() => onPageChange(Math.max(0, offset - limit))}>Previous page</Button>
      <Button type="button" variant="secondary" disabled={loading || offset + limit >= total} onClick={() => onPageChange(offset + limit)}>Next page</Button>
    </div> : null}
  </nav>;
}
