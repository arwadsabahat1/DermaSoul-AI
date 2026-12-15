import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import toast from "react-hot-toast";
import { Bookmark, Filter, Search } from "lucide-react";
import { fetchArticles } from "../api/education";
import { fetchConsultations } from "../api/consultations";
import { fetchProfile } from "../api/profile";
import type { EducationArticleSummary } from "../types/models";
import { getApiErrorMessage } from "../lib/errors";
import { ConditionLibraryCard } from "../components/ui/ConditionLibraryCard";
import { GlassCard } from "../components/ui/GlassCard";
import { mergeEducationLibrary } from "../constants/conditionsCatalog";
import { useAuth } from "../contexts/AuthContext";
import { pickPersonalizedArticles } from "../lib/personalizedEducation";
import { EmptyState } from "../components/ui/EmptyState";
import { Skeleton } from "../components/ui/Skeleton";
import { StateBanner } from "../components/ui/StateBanner";
import { RevealText } from "../components/ui/RevealText";
import "../styles/education.css";

export function EducationPage() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const [search, setSearch] = useState(() => searchParams.get("search") ?? "");
  const [category, setCategory] = useState(() => searchParams.get("category") ?? "");
  const [rawItems, setRawItems] = useState<EducationArticleSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [personalizedPick, setPersonalizedPick] = useState<{
    articles: EducationArticleSummary[];
    note: string | null;
    loading: boolean;
  }>({ articles: [], note: null, loading: Boolean(user) });
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    setSearch(searchParams.get("search") ?? "");
    setCategory(searchParams.get("category") ?? "");
  }, [searchParams]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        setLoading(true);
        setLoadError(null);
        const list = await fetchArticles({
          limit: 200,
          offset: 0,
        });
        if (!cancelled) setRawItems(list);
      } catch (e) {
        if (!cancelled) {
          const msg = getApiErrorMessage(e);
          setLoadError(msg);
          toast.error(msg);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const fullLibrary = useMemo(() => mergeEducationLibrary(rawItems), [rawItems]);

  useEffect(() => {
    if (!user) {
      setPersonalizedPick({ articles: [], note: null, loading: false });
      return;
    }
    let cancelled = false;
    void (async () => {
      setPersonalizedPick((p) => ({ ...p, loading: true }));
      try {
        const [prof, consultations] = await Promise.all([
          fetchProfile(),
          fetchConsultations(1, 0),
        ]);
        if (cancelled) return;
        const latest = consultations.items[0] ?? null;
        const merged = mergeEducationLibrary(rawItems);
        const { articles, note } = pickPersonalizedArticles(merged, latest, prof?.known_allergies ?? null);
        setPersonalizedPick({ articles, note, loading: false });
      } catch {
        if (!cancelled) setPersonalizedPick({ articles: [], note: null, loading: false });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user, rawItems]);

  const categories = useMemo(() => {
    return [...new Set(fullLibrary.map((a) => a.category).filter(Boolean))].sort();
  }, [fullLibrary]);

  const sortedItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    const cat = category.trim().toLowerCase();

    let list = fullLibrary;
    if (q) {
      list = list.filter((a) => {
        const hay = `${a.title} ${a.summary ?? ""} ${a.slug} ${a.category} ${a.warnings ?? ""}`.toLowerCase();
        return hay.includes(q);
      });
    }
    if (cat) {
      list = list.filter((a) => a.category.toLowerCase() === cat);
    }
    return [...list].sort((a, b) => a.title.localeCompare(b.title));
  }, [fullLibrary, search, category]);

  return (
    <div className="ds-library text-slate-text">
      <section className="ds-editorial-hero relative overflow-hidden pb-12 pt-8 md:pb-16 md:pt-12">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_80%_60%_at_50%_-20%,rgb(255_255_255/0.16),transparent)]"
        />
        <div className="relative mx-auto max-w-7xl px-4 md:px-6">
          <h1
            className="text-3xl font-semibold tracking-tight text-white md:text-4xl md:leading-tight"
            style={{ fontFamily: "var(--font-display)" }}
          >
            <RevealText>Skin conditions library</RevealText>
          </h1>
          <p className="mt-4 max-w-2xl text-base leading-relaxed text-white/88 md:text-lg">
            Explore dermatology education DermaSoul pairs with analysis—overviews, cautions, and practical guidance. Not a
            substitute for in-person care.
          </p>

          <div className="mt-8 flex flex-col gap-3 md:flex-row md:items-stretch">
            <div className="relative min-w-0 flex-1">
              <Search className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-white/55" />
              <input
                aria-label="Search the skin library"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search by name, symptom, tag…"
                className="w-full rounded-xl border border-white/25 bg-white/15 py-3.5 pl-12 pr-4 text-sm font-medium text-white outline-none backdrop-blur-md transition placeholder:text-white/55 focus:border-white/45 focus:bg-white/20"
              />
            </div>
            <div className="relative md:max-w-[200px]">
              <Filter className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-white/55" />
              <select
                aria-label="Filter skin library by category"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full cursor-pointer appearance-none rounded-xl border border-white/25 bg-white/15 py-3.5 pl-10 pr-10 text-sm font-semibold text-white outline-none backdrop-blur-md focus:border-white/45"
              >
                <option value="">All categories</option>
                {categories.map((c) => (
                  <option key={c} value={c} className="text-slate-text">
                    {c}
                  </option>
                ))}
              </select>
              <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-white/70">▾</span>
            </div>
          </div>
          <p className="mt-4 text-sm text-white/65">
            {loading ? "Loading library…" : `Showing ${sortedItems.length} article${sortedItems.length === 1 ? "" : "s"}`}
          </p>
        </div>
      </section>

      <div className="mx-auto max-w-7xl px-4 py-10 md:px-6 md:py-14">
        {loadError ? <StateBanner tone="error">{loadError}</StateBanner> : null}
        {user && personalizedPick.articles.length > 0 ? (
          <section className="mb-12 rounded-3xl border border-teal/[0.2] bg-gradient-to-br from-teal/[0.09] via-card to-card p-5 shadow-card md:p-8">
            <div className="flex flex-wrap items-center gap-2">
              <Bookmark className="h-5 w-5 shrink-0 text-teal-strong" aria-hidden />
              <h2 className="text-xl font-semibold text-teal-deep md:text-2xl" style={{ fontFamily: "var(--font-display)" }}>
                Picked for your latest analysis
              </h2>
            </div>
            {personalizedPick.note ? (
              <p className="mt-3 text-sm leading-relaxed text-slate-text/80">{personalizedPick.note}</p>
            ) : (
              <p className="mt-3 text-sm text-slate-text/80">
                Based on your most recent Skin Analysis prediction and categories in the library.
              </p>
            )}
            <p className="mt-2 text-xs text-slate-text/80">Recommendations are educational prompts, not confirmed diagnoses.</p>
            <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {personalizedPick.articles.map((article, index) => (
                <ConditionLibraryCard key={article.slug} article={article} index={index} recommended />
              ))}
            </div>
          </section>
        ) : user && personalizedPick.loading ? (
          <p className="mb-8 text-sm text-slate-text/80">Personalizing picks from your profile…</p>
        ) : null}

        <div className="grid gap-6 sm:grid-cols-2 xl:grid-cols-3">
          {loading
            ? Array.from({ length: 6 }).map((_, i) => (
                <GlassCard key={`s-${i}`} className="space-y-3 p-5">
                  <Skeleton className="h-36 w-full" />
                  <Skeleton className="h-3 w-1/3" />
                  <Skeleton className="h-6 w-2/3" />
                  <Skeleton className="h-16 w-full" />
                </GlassCard>
              ))
            : null}
          {sortedItems.map((article, index) => (
            <ConditionLibraryCard key={article.slug} article={article} index={index} />
          ))}
        </div>

        {!loading && sortedItems.length === 0 ? (
          <div className="mt-8">
            <EmptyState title="No articles match" body="Try clearing search or choosing “All categories”." />
          </div>
        ) : null}
      </div>
    </div>
  );
}
