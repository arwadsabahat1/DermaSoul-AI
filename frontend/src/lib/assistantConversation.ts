/** Browser-memory conversation lifecycle. No storage, network or patient-data access. */
export const ASSISTANT_MAX_MESSAGE = 4000;
const MAX_TURNS = 12;
const MAX_HISTORY_CHARS = 16000;
export type AssistantReply = { text: string; actionIds?: readonly string[]; sourceIds?: readonly string[]; choiceIds?: readonly string[]; kind?: "app" | "education" | "assessment" | "case" | "caution" };
export type AssistantTurn = {
  id: number;
  question: string;
  state: "pending" | "complete" | "unavailable" | "stopped";
  answer?: string;
  actionIds?: readonly string[];
  sourceIds?: readonly string[];
  choiceIds?: readonly string[];
  kind?: AssistantReply["kind"];
};
export type AssistantSnapshot = {
  draft: string;
  turns: readonly AssistantTurn[];
  pending: boolean;
  notice: string;
};
export type AssistantReplyContext = Pick<AssistantReply, "kind" | "sourceIds">;
export type AssistantTransport = (question: string, signal: AbortSignal, previous?: AssistantReplyContext) => Promise<string | AssistantReply>;

export class AssistantNotConnected extends Error {}

/** Phase 2 deliberately sends nothing. A provider/API belongs to a later phase. */
export const disconnectedAssistant: AssistantTransport = async () => {
  throw new AssistantNotConnected();
};

export function createAssistantConversation(
  transport: AssistantTransport = disconnectedAssistant,
  timeoutMs = 30000,
) {
  let snapshot: AssistantSnapshot = { draft: "", turns: [], pending: false, notice: "" };
  const listeners = new Set<() => void>();
  let sequence = 0;
  let epoch = 0;
  let active: { controller: AbortController; timer: ReturnType<typeof setTimeout> } | undefined;
  const publish = (next: AssistantSnapshot) => {
    snapshot = next;
    listeners.forEach(listener => listener());
  };
  const invalidate = () => {
    ++epoch;
    if (active) { clearTimeout(active.timer); active.controller.abort(); active = undefined; }
  };
  async function submit(retryId?: number) {
    if (snapshot.pending) return;
    const previous = snapshot.turns.find(turn => turn.id === retryId);
    if (retryId !== undefined && (!previous || !["unavailable", "stopped"].includes(previous.state))) return;
    const question = (previous?.question ?? snapshot.draft).trim();
    if (!question || question.length > ASSISTANT_MAX_MESSAGE) {
      publish({ ...snapshot, notice: `Enter a message between 1 and ${ASSISTANT_MAX_MESSAGE} characters.` });
      return;
    }
    if (!previous && (snapshot.turns.length >= MAX_TURNS ||
      snapshot.turns.reduce((total, turn) => total + turn.question.length + (turn.answer?.length ?? 0), 0) + question.length > MAX_HISTORY_CHARS)) {
      publish({ ...snapshot, notice: "This temporary conversation is full. Clear chat to start again." });
      return;
    }
    const id = previous?.id ?? ++sequence;
    const currentEpoch = ++epoch;
    const controller = new AbortController();
    const finish = (state: AssistantTurn["state"], notice: string, answer?: string, details?: Omit<AssistantReply, "text">) => {
      if (epoch !== currentEpoch) return;
      if (active) { clearTimeout(active.timer); active = undefined; }
      publish({ ...snapshot, pending: false, notice,
        draft: state === "complete" && snapshot.draft.trim() === question ? "" : snapshot.draft,
        turns: snapshot.turns.map(turn => turn.id === id ? { ...turn, state, answer, ...details } : turn) });
    };
    const turn: AssistantTurn = { id, question, state: "pending" };
    active = { controller, timer: setTimeout(() => {
      finish("unavailable", "The request timed out. You can retry or keep your draft.");
      ++epoch;
      controller.abort();
    }, timeoutMs) };
    publish({ ...snapshot, pending: true, notice: "Preparing a response…",
      turns: previous ? snapshot.turns.map(item => item.id === id ? turn : item) : [...snapshot.turns, turn] });
    try {
      const previousReply = snapshot.turns.filter(item => item.id < id && item.state === "complete").at(-1);
      // Only provenance of the immediately preceding completed answer is needed
      // for bounded public-condition follow-ups. Clear/dispose removes it naturally.
      const reply = await transport(question, controller.signal, previousReply ? { kind: previousReply.kind, sourceIds: previousReply.sourceIds } : undefined);
      if (epoch !== currentEpoch) return;
      const answer = typeof reply === "string" ? reply : reply?.text;
      const actionIds = typeof reply === "string" ? undefined : reply?.actionIds;
      const sourceIds = typeof reply === "string" ? undefined : reply?.sourceIds;
      const choiceIds = typeof reply === "string" ? undefined : reply?.choiceIds;
      const kind = typeof reply === "string" ? undefined : reply?.kind;
      const safeIds = (ids: unknown, limit: number) => ids === undefined || (Array.isArray(ids) && ids.length <= limit && ids.every(id => typeof id === "string" && /^[a-z0-9:-]{1,100}$/.test(id)));
      if (typeof answer !== "string" || !answer.trim() || answer.length > 12000 ||
        (actionIds !== undefined && (!Array.isArray(actionIds) || actionIds.length > 4 ||
          actionIds.some(id => typeof id !== "string" || !/^[a-z-]{1,40}$/.test(id)))) ||
        !safeIds(sourceIds, 5) || !safeIds(choiceIds, 4) ||
        (kind !== undefined && !["app", "education", "assessment", "case", "caution"].includes(kind))) throw new Error("Invalid response");
      finish("complete", "Response ready.", answer, { actionIds: actionIds ? [...new Set(actionIds)] : undefined,
        sourceIds: sourceIds ? [...new Set(sourceIds)] : undefined, choiceIds: choiceIds ? [...new Set(choiceIds)] : undefined, kind });
    } catch (error) {
      finish("unavailable", error instanceof AssistantNotConnected
        ? "Replies aren’t connected yet. Nothing was sent."
        : "A response is unavailable. You can retry or keep your draft.");
    }
  }
  return {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    setDraft: (draft: string) => publish({ ...snapshot, draft: draft.slice(0, ASSISTANT_MAX_MESSAGE), notice: snapshot.pending ? snapshot.notice : "" }),
    submit,
    stop: () => {
      if (!snapshot.pending) return;
      invalidate();
      publish({ ...snapshot, pending: false, notice: "Stopped. Your draft is still available.",
        turns: snapshot.turns.map(turn => turn.state === "pending" ? { ...turn, state: "stopped" } : turn) });
    },
    clear: () => { invalidate(); publish({ draft: "", turns: [], pending: false, notice: "Chat cleared from this browser session." }); },
    dispose: () => { invalidate(); snapshot = { draft: "", turns: [], pending: false, notice: "" }; listeners.clear(); },
  };
}
