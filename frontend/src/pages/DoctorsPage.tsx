import { useState } from "react";
import { Link } from "react-router-dom";
import { Search, Video } from "lucide-react";
import { ProviderCard } from "../components/ui/ProviderCard";
import { fetchDermatologistPage } from "../api/dermatologists";
import { GlassCard } from "../components/ui/GlassCard";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/EmptyState";
import { Skeleton } from "../components/ui/Skeleton";
import { StateBanner } from "../components/ui/StateBanner";

import { useCatalog } from "../hooks/useCatalog";
import { CatalogPager } from "../components/ui/CatalogPager";

export function DoctorsPage() {
  const [search, setSearch] = useState("");
  const [telemedicineOnly, setTelemedicineOnly] = useState(false);

  const catalog = useCatalog(fetchDermatologistPage, { search, telemedicine_only: telemedicineOnly });
  const { items: rows, loading, error: loadError } = catalog;
  const filteredRows = rows;

  return (
    <div className="ds-doctors space-y-6 pb-10">
      <PageHeader
        eyebrow="Dermatology support"
        title="Find the right next conversation"
        description="Explore listed dermatology providers by location, specialty, or telemedicine availability. Contact a provider to confirm credentials, services, and appointment details."
      />
      <StateBanner>To request a review inside DermaSoul, <Link to="/app/consultations" className="font-semibold underline">open a saved consultation</Link> and choose an approved doctor under “Request a dermatologist review”. The directory’s booking and contact options remain available.</StateBanner>
      <GlassCard className="overflow-visible border-teal/15 bg-linear-to-br from-white via-white to-teal/4 p-5 md:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-bold uppercase tracking-[0.24em] text-teal">Provider search</p>
            <h2 className="mt-1 text-xl font-semibold text-forest-900">Explore the directory</h2>
          </div>
          {!loading ? (
            <span className="rounded-full bg-teal/10 px-3 py-1.5 text-xs font-semibold text-teal-deep" aria-live="polite">
              {catalog.total} {catalog.total === 1 ? "provider" : "providers"}
            </span>
          ) : null}
        </div>
        <div className="mt-4 grid gap-4 md:grid-cols-[minmax(0,1fr)_auto] md:items-end">
          <label className="text-sm font-semibold text-forest-900">
            Search by name, location, specialty, condition, or language
            <span className="relative mt-1.5 block">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-forest-900/80" aria-hidden />
            <input
              type="search" maxLength={200}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="e.g. acne, Islamabad, telemedicine"
              className="w-full rounded-xl border border-card-border bg-white py-3 pl-10 pr-3 text-sm font-normal text-forest-900 placeholder:text-forest-900/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-deep"
            />
            </span>
          </label>
          <label className={`flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border px-4 py-3 text-sm font-semibold transition ${telemedicineOnly ? "border-teal bg-teal/8 text-teal-deep" : "border-card-border bg-white/70 text-forest-900/80 hover:bg-white"}`}>
            <input
              type="checkbox"
              checked={telemedicineOnly}
              onChange={(event) => setTelemedicineOnly(event.target.checked)}
              className="h-4 w-4 accent-teal"
            />
            <Video className="h-4 w-4" aria-hidden />
            Telemedicine
          </label>
        </div>
        {(search || telemedicineOnly) ? (
          <button
            type="button"
            onClick={() => { setSearch(""); setTelemedicineOnly(false); }}
            className="mt-3 rounded-lg px-2 py-1 text-xs font-semibold text-teal-deep underline underline-offset-2 hover:bg-teal/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-deep"
          >
            Clear filters
          </button>
        ) : null}
      </GlassCard>
      <CatalogPager {...catalog} onPageChange={catalog.setOffset} />
      {loadError ? <StateBanner tone="error">{loadError} <button onClick={catalog.reload} className="font-semibold underline">Retry directory</button></StateBanner> : null}
      {loading ? (
        <div className="grid gap-5 md:grid-cols-2" aria-label="Loading provider directory">
          {Array.from({ length: 4 }).map((_, index) => (
            <GlassCard key={index} className="space-y-4 p-5">
              <div className="flex gap-3"><Skeleton className="h-12 w-12 rounded-full" /><div className="flex-1 space-y-2"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-4 w-1/2" /></div></div>
              <Skeleton className="h-4 w-3/4" /><Skeleton className="h-10 w-full" />
            </GlassCard>
          ))}
        </div>
      ) : null}
      {!loading && filteredRows.length > 0 ? (
        <div className="grid gap-5 md:grid-cols-2" aria-live="polite">
          {filteredRows.map((doctor, index) => (
            <ProviderCard key={doctor.id} doctor={doctor} index={index} />
          ))}
        </div>
      ) : null}
      {!loading && !loadError && catalog.total === 0 ? (
        <EmptyState title={search || telemedicineOnly ? "No matching providers" : "No dermatologists listed yet"} body={search || telemedicineOnly ? "Try a different search term or clear the telemedicine filter." : "Ask an administrator to add dermatology referrals."} />
      ) : null}
      {!loading && !loadError && catalog.total > 0 && filteredRows.length === 0 ? (
        <EmptyState title="No matching providers" body="Try a different search term or clear the telemedicine filter." />
      ) : null}
    </div>
  );
}
