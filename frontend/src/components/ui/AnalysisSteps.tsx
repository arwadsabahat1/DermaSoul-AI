import { Check, Circle, LoaderCircle, X } from "lucide-react";

/** Status comes only from the saved job; no timers or fabricated percentage. */
export function AnalysisSteps({ status }: { status: "queued" | "processing" | "completed" | "failed" }) {
  const done = status === "completed";
  const failed = status === "failed";
  const steps = [
    { label: "Request saved", state: "done" },
    { label: failed ? "Could not complete" : done ? "Analysis complete" : status === "queued" ? "Waiting in queue" : "Analyzing", state: failed ? "error" : done ? "done" : "current" },
    { label: "Assessment ready", state: done ? "done" : "pending" },
  ];
  return <ol className="ds-analysis-track" aria-label="Analysis progress">
    {steps.map(({ label, state }) => {
      const Icon = state === "done" ? Check : state === "error" ? X : state === "current" ? LoaderCircle : Circle;
      return <li key={state === "error" || state === "current" ? "analysis" : label} data-state={state} aria-current={state === "current" ? "step" : undefined}>
        <span className="ds-analysis-node"><Icon aria-hidden="true" /></span><span>{label}</span>
      </li>;
    })}
  </ol>;
}
