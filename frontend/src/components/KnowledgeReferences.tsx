import { useId } from "react";
import { Link } from "react-router-dom";
import { CONDITION_KNOWLEDGE_FE } from "../constants/conditionKnowledgeData";
import { slugifyConditionLabel } from "../constants/conditionsCatalog";
import type { ConsultationDetail } from "../types/models";
import { GlassCard } from "./ui/GlassCard";

type ReferenceAssessment = Pick<ConsultationDetail,
  "predicted_disease" | "condition_explanation" | "retrieved_knowledge"
>;

const normalized = (value: string) => value.trim().toLowerCase();

export function KnowledgeReferences({ assessment }: { assessment: ReferenceAssessment }) {
  const headingId = useId();
  const seen = new Set<string>();
  const references = (assessment.retrieved_knowledge ?? [])
    .map(title => title.trim())
    .filter(title => {
      const key = normalized(title);
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  if (!references.length) return null;

  // Saved retrieval titles are references, not additional model predictions.
  // Only label a main reference when it actually matches the saved prediction.
  const main = references.find(title => normalized(title) === normalized(assessment.predicted_disease));
  const others = references.filter(title => title !== main);

  function reference(title: string, primary = false) {
    const knowledge = CONDITION_KNOWLEDGE_FE.find(row =>
      normalized(row.model_class) === normalized(title) || normalized(row.condition_name) === normalized(title),
    );
    const description = (primary ? assessment.condition_explanation?.trim() : null) || knowledge?.brief_overview;
    return (
      <div className="min-w-0 space-y-2 break-words">
        <h3 className="font-semibold text-forest-900">{title}</h3>
        <p className="text-sm leading-relaxed text-forest-900/80">
          {description || "No overview is available for this saved reference."}
        </p>
        {knowledge ? (
          <Link
            to={`/conditions/${slugifyConditionLabel(knowledge.model_class)}`}
            className="inline-block rounded text-sm font-semibold text-teal-deep underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-4"
            aria-label={`View reference information about ${title}`}
          >
            View reference information
          </Link>
        ) : null}
      </div>
    );
  }

  return (
    <GlassCard>
      <section aria-labelledby={headingId} className="min-w-0">
        <h2 id={headingId} className="text-lg font-medium text-forest-900">Reference information considered</h2>
        <p className="mt-2 text-sm leading-relaxed text-forest-900/80">
          References saved while preparing this assessment. These matches do not confirm a diagnosis
          and are not a ranked list of conditions you have.
        </p>
        {main ? (
          <div className="mt-5 rounded-2xl border border-card-border bg-page p-4">
            <p className="mb-2 text-xs font-semibold text-forest-900/80">Main condition reference</p>
            {reference(main, true)}
          </div>
        ) : null}
        {others.length ? (
          <details className="mt-5 border-t border-card-border pt-3">
            <summary className="cursor-pointer rounded py-2 text-sm font-semibold text-teal-deep focus-visible:outline-2 focus-visible:outline-offset-4">
              {main ? "Other information matches" : "Saved information matches"} ({others.length})
            </summary>
            <ul className="mt-3 space-y-5">
              {others.map(title => <li key={normalized(title)}>{reference(title)}</li>)}
            </ul>
          </details>
        ) : null}
        <p className="mt-4 text-xs leading-relaxed text-forest-900/80">
          Conditions can share symptoms. Additional descriptions are educational library overviews;
          a search match does not mean you have that condition.
        </p>
      </section>
    </GlassCard>
  );
}
