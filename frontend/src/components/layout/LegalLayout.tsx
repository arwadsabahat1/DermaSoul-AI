import { useLayoutEffect, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowUpRight, Mail, ShieldCheck } from "lucide-react";
import "../../styles/legal.css";
import { SUPPORT_EMAIL } from "../../constants/site";

export const LEGAL_EMAIL = SUPPORT_EMAIL;
export const LEGAL_UPDATED = "16 December 2026";
export type LegalSection = { id: string; title: string; content: ReactNode };

export function LegalLayout({ kind, title, description, summary, sections }: {
  kind: "privacy" | "terms"; title: string; description: string; summary: ReactNode; sections: LegalSection[];
}) {
  const { hash } = useLocation();
  // A direct hash URL can arrive before this lazy page exists in the DOM.
  useLayoutEffect(() => {
    if (!hash) return;
    try { document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView({ block: "start", behavior: "instant" }); }
    catch { /* Ignore a malformed fragment; the policy remains readable. */ }
  }, [hash]);

  return <div className="ds-legal">
    <header className="ds-legal-hero">
      <span className="ds-legal-eyebrow"><ShieldCheck size={16} aria-hidden="true" /> Clarity & trust</span>
      <h1>{title}</h1>
      <p>{description}</p>
      <div className="ds-legal-meta"><span>Last updated <time dateTime="2026-12-16">{LEGAL_UPDATED}</time></span><span>DermaSoul academic project</span></div>
    </header>
    <div className="ds-legal-summary">{summary}</div>
    <div className="ds-legal-grid">
      <aside className="ds-legal-index">
        <nav aria-label="On this page"><h2>On this page</h2><ol>{sections.map(section => <li key={section.id}><a href={`#${section.id}`}>{section.title}</a></li>)}</ol></nav>
        <Link className="ds-legal-other" to={kind === "privacy" ? "/terms" : "/privacy"}>{kind === "privacy" ? "Terms & conditions" : "Privacy & cookies"}<ArrowUpRight size={16} aria-hidden="true" /></Link>
      </aside>
      <article className="ds-legal-document" aria-label={title}>
        {sections.map((section, index) => <section id={section.id} key={section.id} aria-labelledby={`${section.id}-title`}>
          <span className="ds-legal-number" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
          <h2 id={`${section.id}-title`}>{section.title}</h2>{section.content}
        </section>)}
        <div className="ds-legal-contact"><Mail size={21} aria-hidden="true" /><div><h2>Questions or requests?</h2><p>Contact the DermaSoul project team at <a href={`mailto:${LEGAL_EMAIL}`}>{LEGAL_EMAIL}</a>. Please do not send skin photos, passwords or sensitive medical details by email.</p></div></div>
      </article>
    </div>
  </div>;
}
