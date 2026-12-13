import { fetchAssistantAssessment } from "../api/assistantContext";
import { fetchAssistantCase, type CaseScope } from "../api/assistantCase";
import { caseTopic, explainCase } from "./assistantCaseAnswers";
import type { AssistantTransport } from "./assistantConversation";
import type { AssistantAudience } from "./assistantGuidance";
import { answerWithoutModel, assessmentTopic, explainAssessment, questionBoundary, resolveKnowledgeFollowUp } from "./assistantAnswers";

export type SelectedAssessment = { kind?: "assessment"; id: string; created_at: string };
export type SelectedCase = { kind: "case"; id: string; created_at: string; scope: CaseScope };
export type SelectedContext = SelectedAssessment | SelectedCase;
export function createKnowledgeTransport(audience: AssistantAudience, getSelected: () => SelectedContext | null, unavailable: () => void): AssistantTransport {
  return async (question, signal, previous) => {
    if (signal.aborted) throw new Error("Stopped");
    const boundary = questionBoundary(question);
    if (boundary) return boundary;
    const resolved = resolveKnowledgeFollowUp(question, previous);
    if (typeof resolved !== "string") return resolved;
    question = resolved;
    const selected = getSelected();
    const topic = assessmentTopic(question);
    const caseQuestion = caseTopic(question);
    if (!selected || (selected.kind === "case" ? !caseQuestion : !topic)) return answerWithoutModel(question, audience);
    try {
      // Fresh owner-scoped request for every private answer, never a cached prediction,
      // profile dump, guessed ID from a message, or a doctor/admin bypass.
      if (selected.kind === "case") {
        const context = await fetchAssistantCase(selected.id, signal);
        if (signal.aborted) throw new Error("Stopped");
        if (context.id !== selected.id || context.viewer_role !== (selected.scope === "received" ? "doctor" : "patient")) throw new Error("Unexpected case context");
        return explainCase(caseQuestion!, context);
      }
      const context = await fetchAssistantAssessment(selected.id, signal);
      if (signal.aborted) throw new Error("Stopped");
      if (context.id !== selected.id) throw new Error("Unexpected context");
      return explainAssessment(topic!, context, new Date().toLocaleTimeString());
    } catch {
      if (signal.aborted) throw new Error("Stopped");
      // Discard all earlier private answers on access/read failure. No stale fallback.
      unavailable();
      throw new Error("Assessment unavailable");
    }
  };
}
