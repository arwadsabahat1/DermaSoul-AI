import type { CSSProperties } from "react";
import { ArrowRight, BookOpen } from "lucide-react";
import { Link } from "react-router-dom";
import type { EducationArticleSummary } from "../../types/models";
import { conditionSlugForArticle } from "../../constants/conditionsCatalog";
import { getConditionKnowledgeBySlug } from "../../constants/conditionKnowledgeData";
import { ConditionCoverImage } from "./ConditionCoverImage";

export function ConditionLibraryCard({ article, index = 0, recommended = false }: {
  article: EducationArticleSummary; index?: number; recommended?: boolean;
}) {
  const slug = conditionSlugForArticle(article);
  const knowledge = getConditionKnowledgeBySlug(slug);
  const Heading = recommended ? "h3" : "h2";
  return <article className="ds-library-card ds-condition-card"
    style={{ "--condition-delay": `${Math.min(index, 5) * 35}ms` } as CSSProperties}>
    <Link to={`/conditions/${article.slug}`} aria-label={`Read overview: ${article.title}`}>
      <div className="ds-condition-card-visual">
        <ConditionCoverImage slug={slug} alt="" className="ds-condition-card-image" />
        <span className="ds-condition-card-badge"><BookOpen size={12} aria-hidden="true" /> Skin guide</span>
      </div>
      <div className="ds-condition-card-body">
        <p className="ds-condition-category">{article.category.replaceAll(/[-_]/g, " ")}</p>
        <Heading>{article.title.replace(/: educational overview$/i, "")}</Heading>
        <p className="ds-condition-card-overview">{article.summary ?? knowledge?.brief_overview ?? "Open this guide for the full educational overview."}</p>
        {knowledge?.common_signs.length ? <div className="ds-condition-card-signs" aria-label="Example signs">
          {knowledge.common_signs.slice(0, 2).map(sign => <span key={sign}>{sign}</span>)}
        </div> : null}
        <div className="ds-condition-card-footer">
          <span className="ds-condition-card-action">Read overview <ArrowRight size={16} aria-hidden="true" /></span>
          <span className="ds-condition-card-note">Education, not a diagnosis</span>
        </div>
      </div>
    </Link>
  </article>;
}
