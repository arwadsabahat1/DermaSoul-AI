import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import toast from "react-hot-toast";
import axios from "axios";
import { ArrowLeft, ArrowUpRight, BookOpen, ChevronDown, CircleHelp, Droplets, Eye, Leaf, ShieldCheck, ShieldAlert, Sparkles, type LucideIcon } from "lucide-react";
import { fetchArticle, fetchArticleKnowledge } from "../api/education";
import type { EducationArticle, EducationKnowledge } from "../types/models";
import { Skeleton, SkeletonLines } from "../components/ui/Skeleton";
import { getApiErrorMessage } from "../lib/errors";
import { ConditionCoverImage } from "../components/ui/ConditionCoverImage";
import { conditionCoverAlt } from "../constants/conditionCovers";
import { buildFallbackArticleForSlug, conditionSlugForArticle, isCanonicalEducationSlug } from "../constants/conditionsCatalog";
import { getConditionKnowledgeBySlug } from "../constants/conditionKnowledgeData";
import "../styles/education.css";

type LoadState = "loading" | "ready" | "missing";

function nonEmpty(value: string | null | undefined): string | null {
  const v = (value ?? "").trim();
  return v.length > 0 ? v : null;
}

function hydrateArticleContent(article: EducationArticle, slug: string): EducationArticle {
  const fallback = buildFallbackArticleForSlug(slug);
  if (!fallback) return article;

  const merged = { ...article };
  merged.summary = nonEmpty(article.summary) ?? fallback.summary;
  merged.content = nonEmpty(article.content) ?? fallback.content;
  merged.warnings = nonEmpty(article.warnings) ?? fallback.warnings;
  merged.precautions = nonEmpty(article.precautions) ?? fallback.precautions;
  merged.when_to_seek_doctor = nonEmpty(article.when_to_seek_doctor) ?? fallback.when_to_seek_doctor;
  merged.source_urls = nonEmpty(article.source_urls) ?? fallback.source_urls;
  return merged;
}

function parseSources(raw: string | null | undefined): string[] {
  const text = (raw ?? "").trim();
  if (!text) return [];
  return text
    .split(/\r?\n|,/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function GuideSection({ title, description, icon: Icon, children, defaultOpen = false }: {
  title: string; description: string; icon: LucideIcon; children: ReactNode; defaultOpen?: boolean;
}) {
  return <details className="ds-condition-disclosure" open={defaultOpen}>
    <summary><span className="ds-condition-section-icon"><Icon size={19} aria-hidden="true" /></span>
      <span><strong>{title}</strong><small>{description}</small></span><ChevronDown size={17} aria-hidden="true" /></summary>
    <div className="ds-condition-disclosure-body">{children}</div>
  </details>;
}

function GuidanceList({ items }: { items: string[] }) {
  return <ul className="ds-condition-guidance-list">{items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>;
}

function TextBlocks({ text }: { text: string }) {
  return <div className="ds-condition-text-blocks">{text.split(/\n\s*\n/).filter(block => block.trim()).map((block, index) => <p key={index}>{block}</p>)}</div>;
}

function SourceReference({ source }: { source: string }) {
  let url: URL | null = null;
  try { const candidate = new URL(source); if (["http:", "https:"].includes(candidate.protocol) && !candidate.username && !candidate.password) url = candidate; } catch { /* Preserve non-URL references as plain text. */ }
  return url ? <a href={url.href} target="_blank" rel="noopener noreferrer"><span><strong>{url.hostname.replace(/^www\./, "")}</strong><small>{url.pathname.replaceAll(/[-_/]/g, " ").trim() || "Reference website"}</small></span><ArrowUpRight size={17} aria-hidden="true" /></a> : <span className="ds-condition-source-text">{source}</span>;
}

export function EducationDetailPage() {
  const { slug } = useParams<{ slug: string }>();
  const [article, setArticle] = useState<EducationArticle | null>(null);
  const [knowledge, setKnowledge] = useState<EducationKnowledge | null>(null);
  const [loadState, setLoadState] = useState<LoadState>("loading");

  useEffect(() => {
    if (!slug) {
      setLoadState("missing");
      return;
    }
    let cancelled = false;
    setLoadState("loading");
    setArticle(null);
    setKnowledge(null);
    void (async () => {
      try {
        const [data, knowledgeData] = await Promise.all([
          fetchArticle(slug),
          fetchArticleKnowledge(slug).catch(() => null),
        ]);
        if (!cancelled) {
          setArticle(hydrateArticleContent(data, slug));
          setKnowledge(knowledgeData);
          setLoadState("ready");
        }
      } catch (e) {
        if (cancelled) return;
        const fallback = buildFallbackArticleForSlug(slug);
        const allowFallback =
          fallback &&
          axios.isAxiosError(e) &&
          (e.response?.status === 404 || e.code === "ERR_NETWORK");
        if (allowFallback) {
          setArticle(fallback);
          const knowledgeData = await fetchArticleKnowledge(slug).catch(() => null);
          if (cancelled) return;
          setKnowledge(knowledgeData);
          setLoadState("ready");
          if (e.code === "ERR_NETWORK") {
            toast("Showing a default overview until the library connection is restored.");
          }
        } else {
          toast.error(getApiErrorMessage(e, "Article not found."));
          setLoadState("missing");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [slug]);

  if (loadState === "loading") {
    return (
      <div className="mx-auto max-w-4xl space-y-4 bg-page px-4 pb-16 pt-4 md:px-6 md:pt-6">
        <Skeleton className="h-10 w-36" />
        <Skeleton className="h-56 w-full" />
        <Skeleton className="h-8 w-2/3" />
        <SkeletonLines rows={6} />
      </div>
    );
  }

  if (loadState === "missing" || !article) {
    return (
      <div className="mx-auto max-w-lg bg-page px-4 py-16 text-center">
        <Link to="/conditions" className="inline-flex items-center gap-2 text-sm font-semibold text-teal hover:text-teal-strong">
          <ArrowLeft className="h-4 w-4" /> Library
        </Link>
        <p className="mt-6 text-lg font-semibold text-forest-900">Article not available</p>
        <p className="mt-2 text-sm text-forest-900/80">
          This slug is not in the education library. Return to the conditions list to choose a topic.
        </p>
      </div>
    );
  }

  const guide = knowledge ?? getConditionKnowledgeBySlug(conditionSlugForArticle(article));
  const showOfflineNote = article.id.startsWith("catalog-") && slug && isCanonicalEducationSlug(slug);
  const mergedSources = [...new Set([...(guide?.source_urls ?? []), ...parseSources(article.source_urls)])];
  const overview = nonEmpty(knowledge?.brief_overview) ?? nonEmpty(article.summary) ?? nonEmpty(guide?.brief_overview);
  const signs = guide?.common_signs ?? [];
  const triggers = guide?.common_triggers_or_causes ?? [];
  const care = guide?.general_care_guidance ?? [];
  const otc = guide?.otc_support_guidance ?? [];
  const avoid = guide?.what_to_avoid ?? [];
  const redFlags = guide?.red_flags ?? [];
  const seekCare = [...new Set([nonEmpty(guide?.when_to_seek_doctor), nonEmpty(article.when_to_seek_doctor)].filter((value): value is string => Boolean(value)))];
  // The fallback warning repeats these exact red flags; show the full list once.
  const repeatedWarning = redFlags.length > 0 && article.warnings === `Seek prompt evaluation if you notice: ${redFlags.join("; ")}.`;
  const warnings = repeatedWarning ? null : nonEmpty(article.warnings);
  const genericSafety = !redFlags.length && !seekCare.length && !warnings;

  return (
    <article className="ds-condition-detail" key={article.slug}>
      <div className="ds-condition-breadcrumb"><Link to="/conditions"><ArrowLeft size={16} aria-hidden="true" /> Back to skin library</Link><span><BookOpen size={14} aria-hidden="true" /> Educational guide</span></div>
      <header className="ds-condition-hero">
        <div className="ds-condition-hero-copy">
          <span className="ds-condition-topic">{article.category.replaceAll(/[-_]/g, " ")}</span>
          <h1>{article.title.replace(/: educational overview$/i, "")}</h1>
          {overview ? <p>{overview}</p> : null}
          <span className="ds-condition-education-note"><ShieldCheck size={16} aria-hidden="true" /> Information to support a conversation with your clinician.</span>
        </div>
        <figure className="ds-condition-hero-image">
          <ConditionCoverImage slug={conditionSlugForArticle(article)} alt={conditionCoverAlt(article.title)} loading="eager" />
          <figcaption>Clinical reference image · appearances can vary</figcaption>
        </figure>
      </header>
      <p className="ds-condition-medical-note"><ShieldCheck size={17} aria-hidden="true" /> Educational information, not a diagnosis. Do not delay medical care based on this guide.</p>
      {showOfflineNote ? <p className="ds-condition-fallback-note">You are viewing the built-in overview. Further article updates will appear when available.</p> : null}
      <nav className="ds-condition-sections" aria-label="On this page">
        {signs.length ? <a href="#condition-signs"><Eye size={15} aria-hidden="true" /> Common signs</a> : null}
        <a href="#condition-care"><Leaf size={15} aria-hidden="true" /> Care & guidance</a>
        <a href="#condition-safety"><ShieldAlert size={15} aria-hidden="true" /> When to get help</a>
        {mergedSources.length ? <a href="#condition-sources"><BookOpen size={15} aria-hidden="true" /> Sources</a> : null}
      </nav>
      <div className="ds-condition-reading-grid">
        <div className="ds-condition-main-column">
          {signs.length ? <section id="condition-signs" className="ds-condition-section ds-condition-signs">
            <div className="ds-condition-section-heading"><span className="ds-condition-section-icon"><Eye size={19} aria-hidden="true" /></span><div><p className="ds-condition-kicker">What you may notice</p><h2>Common signs</h2></div></div>
            <ul className="ds-condition-sign-chips">{signs.map((sign, index) => <li key={`${index}-${sign}`}>{sign}</li>)}</ul>
            <p className="ds-condition-section-hint">These signs can overlap with other conditions. Appearance alone does not confirm a diagnosis.</p>
          </section> : null}
          {triggers.length ? <GuideSection title="Common causes or triggers" description="Explore factors discussed in this guide" icon={Sparkles}>
            <GuidanceList items={triggers} />
          </GuideSection> : null}
          <section id="condition-care" className="ds-condition-care">
            <div className="ds-condition-section-heading"><span className="ds-condition-section-icon"><Leaf size={19} aria-hidden="true" /></span><div><p className="ds-condition-kicker">Read at your own pace</p><h2>Care & guidance</h2></div></div>
            {care.length ? <GuideSection title="General care guidance" description="Everyday care information" icon={Leaf} defaultOpen><GuidanceList items={care} /></GuideSection> : null}
            {otc.length ? <GuideSection title="OTC support guidance" description="Support options and their limits" icon={Droplets}><GuidanceList items={otc} /></GuideSection> : null}
            {avoid.length ? <GuideSection title="What to avoid" description="Habits and products to be cautious about" icon={ShieldCheck}><GuidanceList items={avoid} /></GuideSection> : null}
            <GuideSection title="Full article guidance" description="Read the complete article" icon={BookOpen} defaultOpen={!care.length}><TextBlocks text={article.content} /></GuideSection>
            {article.precautions ? <GuideSection title="Precautions" description="Additional cautions from this article" icon={CircleHelp}><TextBlocks text={article.precautions} /></GuideSection> : null}
          </section>
          {mergedSources.length ? <section id="condition-sources" className="ds-condition-section ds-condition-sources">
            <div className="ds-condition-section-heading"><span className="ds-condition-section-icon"><BookOpen size={19} aria-hidden="true" /></span><div><p className="ds-condition-kicker">Explore the references</p><h2>Sources</h2></div></div>
            <p className="ds-condition-section-hint">Reference websites open in a new tab.</p>
            <ul>{mergedSources.map(source => <li key={source}><SourceReference source={source} /></li>)}</ul>
          </section> : null}
        </div>
        <div className="ds-condition-side-column">
          <section id="condition-safety" className="ds-condition-section ds-condition-safety">
            <div className="ds-condition-section-heading"><span className="ds-condition-section-icon"><ShieldAlert size={19} aria-hidden="true" /></span><div><p className="ds-condition-kicker">Keep in view</p><h2>When to get help</h2></div></div>
            {redFlags.length ? <><h3>Red flags</h3><GuidanceList items={redFlags} /></> : null}
            {genericSafety ? <div className="ds-condition-seek-care"><h3>When to seek a clinician</h3><p>Rapid spread, severe pain, fever, bleeding, or non-healing lesions.</p></div> : null}
            {warnings ? <div className="ds-condition-warning"><h3>Warnings</h3><TextBlocks text={warnings} /></div> : null}
            {seekCare.length ? <div className="ds-condition-seek-care"><h3>When to seek a clinician</h3>{seekCare.map((text, index) => <p key={index}>{text}</p>)}</div> : null}
          </section>
          {guide?.professional_note ? <section className="ds-condition-section ds-condition-professional"><ShieldCheck size={20} aria-hidden="true" /><h2>A note on AI guidance</h2><p>{guide.professional_note}</p></section> : null}
          <section className="ds-condition-next-step"><p className="ds-condition-kicker">Your next conversation</p><h2>Questions are a good start.</h2><p>Use this guide to prepare questions, then confirm care decisions with a qualified clinician.</p><Link to="/clinics">Find a clinic <ArrowUpRight size={16} aria-hidden="true" /></Link></section>
        </div>
      </div>
    </article>
  );
}
