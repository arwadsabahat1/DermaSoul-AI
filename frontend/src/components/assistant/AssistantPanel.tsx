import { useEffect, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ArrowUp, RotateCcw, Square, Trash2, X } from "lucide-react";
import { ASSISTANT_MAX_MESSAGE, createAssistantConversation } from "../../lib/assistantConversation";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import { AssistantOrb } from "./AssistantOrb";
import { appGuideSuggestions, getAssistantAction, type AssistantAudience } from "../../lib/assistantGuidance";
import { createKnowledgeTransport, type SelectedContext } from "../../lib/assistantTransport";
import { selectedCaseAction } from "../../lib/assistantCaseAnswers";
import { getAnswerChoice, getAnswerSource, knowledgeVersion } from "../../lib/assistantAnswers";
import { AssessmentPicker } from "./AssessmentPicker";
import { CasePicker } from "./CasePicker";

type Props = { open: boolean; onClose: () => void; returnFocus: RefObject<HTMLButtonElement | null>; audience: AssistantAudience };

export default function AssistantPanel({ open, onClose, returnFocus, audience }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const location = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(location.search);
  const [selected, setSelected] = useState<SelectedContext | null>(null);
  const selection = useRef<SelectedContext | null>(null);
  const [choosing, setChoosing] = useState<"assessment" | "case" | null>(null);
  const [contextError, setContextError] = useState("");
  const contextFailure = useRef<() => void>(() => {});
  const suggestions = selected?.kind === "case" ? ["Explain selected case", "What happens next in my case?"] : selected ? ["Explain selected assessment", "What does the model confidence score mean?"] : appGuideSuggestions(location.pathname, audience, params.get("inbox") === "1" || params.get("doctor") === "1");
  const reduced = useMotionPreference();
  const [conversation] = useState(() => createAssistantConversation(createKnowledgeTransport(audience, () => selection.current, () => contextFailure.current())));
  contextFailure.current = () => {
    selection.current = null; setSelected(null); conversation.clear();
    setContextError("The selected record is unavailable or access has ended. Its context and earlier replies were cleared. Select it again to retry.");
  };
  function changeSelection(value: SelectedContext | null) {
    conversation.clear(); selection.current = value; setSelected(value); setChoosing(null); setContextError(""); input.current?.focus();
  }
  const state = useSyncExternalStore(conversation.subscribe, conversation.getSnapshot);
  const thread = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = dialog.current;
    return () => { conversation.dispose(); element?.close(); };
  }, [conversation]);
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    const setOrigin = () => {
      const buttonBounds = returnFocus.current?.getBoundingClientRect();
      // Layout offsets are unaffected by the opening transform already in progress.
      if (buttonBounds) element.style.transformOrigin = `${buttonBounds.x + buttonBounds.width / 2 - element.offsetLeft}px ${buttonBounds.y + buttonBounds.height / 2 - element.offsetTop}px`;
    };
    if (open) {
      if (!element.open) { element.showModal(); setOrigin(); input.current?.focus(); }
      return;
    }
    conversation.stop();
    setChoosing(null);
    const finish = () => {
      if (!element.open) return; // The animation and its fallback must release focus only once.
      element.close(); returnFocus.current?.focus();
    };
    if (!element.open || reduced || document.hidden) { finish(); return; }
    setOrigin();
    const appearance = getComputedStyle(element);
    const exit = element.animate([
      { opacity: appearance.opacity, transform: appearance.transform },
      { opacity: 0, transform: "scale(.22) translateY(10px)" },
    ], { duration: 220, easing: "cubic-bezier(.4,0,1,1)", fill: "forwards" });
    // The fallback also releases modal focus if the browser suppresses animation events.
    const timer = window.setTimeout(finish, 260);
    exit.onfinish = finish;
    return () => { clearTimeout(timer); exit.onfinish = null; exit.cancel(); };
  }, [open, reduced, conversation, returnFocus]);
  useEffect(() => {
    if (!open) return;
    const scrollArea = thread.current;
    if (scrollArea) scrollArea.scrollTop = state.turns.length ? scrollArea.scrollHeight : 0;
  }, [state.turns, open]);
  return createPortal(
    <dialog ref={dialog} className="ds-assistant-panel" data-closing={!open} inert={!open} aria-labelledby="care-assistant-title"
      aria-describedby="care-assistant-description" onCancel={event => { event.preventDefault(); onClose(); }}>
      <header className="ds-assistant-header">
        <AssistantOrb busy={state.pending} />
        <h2 id="care-assistant-title">Care assistant</h2>
        {selected || state.draft || state.turns.length ? <button type="button" className="ds-assistant-icon ds-assistant-clear" aria-label="Clear chat" title="Clear chat" onClick={() => changeSelection(null)}><Trash2 aria-hidden="true" /></button> : null}
        <button type="button" className="ds-assistant-icon" aria-label="Close care assistant" onClick={onClose}><X aria-hidden="true" /></button>
      </header>
      <p className="ds-assistant-notice" id="care-assistant-description">Fixed answers · No LLM. Records are read only after you select one.</p>
      <div className="ds-assistant-context">
        {selected ? <><span>Using {selected.kind === "case" ? "shared case" : "assessment"} · {new Date(selected.created_at).toLocaleString()}</span><button type="button" onClick={() => setChoosing(value => value ? null : selected.kind === "case" ? "case" : "assessment")}>Change {selected.kind === "case" ? "case" : "assessment"}</button><button type="button" onClick={() => changeSelection(null)}>Remove {selected.kind === "case" ? "case" : "assessment"}</button></>
          : <><button type="button" onClick={() => { setChoosing(value => value === "assessment" ? null : "assessment"); setContextError(""); }}>Use a saved assessment</button><button type="button" onClick={() => { setChoosing(value => value === "case" ? null : "case"); setContextError(""); }}>Use a shared case</button></>}
      </div>
      <div ref={thread} className="ds-assistant-thread" tabIndex={0} role="region" aria-label="Temporary conversation">
        {contextError ? <p role="alert" className="ds-assistant-context-error">{contextError}</p> : null}
        {choosing === "assessment" ? <AssessmentPicker onSelect={changeSelection} onCancel={() => { setChoosing(null); input.current?.focus(); }} /> : null}
        {choosing === "case" ? <CasePicker isDoctor={audience.isDoctor} onSelect={changeSelection} onCancel={() => { setChoosing(null); input.current?.focus(); }} /> : null}
        {!choosing && state.turns.length === 0 ? <div className="ds-assistant-welcome">
          <h3>How can I help?</h3>
          <p>Choose a question or write your own.</p>
          <div className="ds-assistant-suggestions">{suggestions.map(question =>
            <button type="button" key={question} onClick={() => { conversation.setDraft(question); input.current?.focus(); }}>{question}<ArrowUp aria-hidden="true" /></button>)}</div>
        </div> : <ol className="ds-assistant-turns">{state.turns.map(turn => <li key={turn.id}>
          <div className="ds-assistant-question"><span>You · {turn.state === "complete" ? "Completed" : turn.state === "pending" ? "Preparing" : turn.state === "stopped" ? "Stopped" : "Not sent"}</span><p>{turn.question}</p></div>
          {turn.answer ? <div className="ds-assistant-answer"><span>Care assistant · {turn.kind === "education" ? "Knowledge excerpt" : turn.kind === "assessment" ? "Saved assessment explanation" : turn.kind === "case" ? "Shared case status" : turn.kind === "caution" ? "Scope and cautions" : "App guide"}</span><p>{turn.answer}</p>
            {turn.choiceIds?.length ? <div className="ds-assistant-actions">{turn.choiceIds.map(id => {
              const question = getAnswerChoice(id);
              return question ? <button type="button" key={id} onClick={() => { conversation.setDraft(question); input.current?.focus(); }}>{question}</button> : null;
            })}</div> : null}
            {turn.sourceIds?.length ? <details className="ds-assistant-sources"><summary>Sources and reading links</summary>
              <p>Content comes from existing DermaSoul knowledge or checker rules. Knowledge catalog version {knowledgeVersion.slice(0, 12)}. External reading links come from the entry; they have not been independently reverified for this reply. Some links are general directories.</p>
              <ul>{turn.sourceIds.map(id => { const source = getAnswerSource(id); return source ? <li key={id}>{source.url ? <a href={source.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">{source.title} ↗</a> : <Link to={source.route!}>{source.title}</Link>}</li> : null; })}</ul>
            </details> : null}
            {turn.actionIds?.length ? <div className="ds-assistant-actions">{turn.actionIds.map(id => {
              const action = selectedCaseAction(id, selected) ?? getAssistantAction(id, audience);
              return action ? <button key={id} type="button" onClick={() => {
                // Re-resolve capabilities at click time. Existing router blockers still protect forms.
                const destination = selectedCaseAction(id, selection.current) ?? getAssistantAction(id, audience);
                if (!destination) return;
                if (destination.to === `${location.pathname}${location.search}${location.hash}`) onClose();
                else navigate(destination.to);
              }}>{action.label}<ArrowUp aria-hidden="true" /></button> : null;
            })}</div> : null}
          </div> : null}
          {turn.state === "unavailable" || turn.state === "stopped" ? <button type="button" className="ds-assistant-retry" disabled={state.pending} onClick={() => void conversation.submit(turn.id)}><RotateCcw aria-hidden="true" />Retry this message</button> : null}
        </li>)}</ol>}
      </div>
      <p className="ds-assistant-status" data-pending={state.pending} role="status" aria-live="polite" aria-atomic="true">{state.notice}</p>
      <form className="ds-assistant-composer" onSubmit={event => { event.preventDefault(); void conversation.submit(); }}>
        <label className="sr-only" htmlFor="assistant-message">Your message</label>
        <div className="ds-assistant-input-row">
        <textarea ref={input} id="assistant-message" value={state.draft} maxLength={ASSISTANT_MAX_MESSAGE} rows={2}
          placeholder="Write a message…" onChange={event => conversation.setDraft(event.target.value)}
          aria-describedby="assistant-input-help" />
          {/* React reuses this button as Send after stopping. Cancel the click's
              native default so its new submit type cannot restart the request. */}
          {state.pending ? <button type="button" className="ds-assistant-submit" aria-label="Stop response" title="Stop response" onClick={event => { event.preventDefault(); conversation.stop(); input.current?.focus(); }}><Square aria-hidden="true" /></button>
            : <button type="submit" className="ds-assistant-submit" aria-label="Send message" title="Send message" disabled={!state.draft.trim()}><ArrowUp aria-hidden="true" /></button>}
        </div>
        <p className="sr-only" id="assistant-input-help">Up to {ASSISTANT_MAX_MESSAGE} characters. Ask one clear question and name the feature or condition. Don’t enter passwords or reset links.</p>
        {state.draft.length >= ASSISTANT_MAX_MESSAGE - 500 ? <p className="ds-assistant-count">{state.draft.length}/{ASSISTANT_MAX_MESSAGE} characters</p> : null}
        <details className="ds-assistant-about"><summary>About this guide</summary><p>Answers use predefined app guidance and existing knowledge excerpts, without an LLM. Messages stay in browser memory and are not sent to an AI provider. An explicitly selected assessment reads saved predictions, scores, risk and caution notes. An explicitly selected shared case reads workflow status, counts, feedback availability and appointment status/times, not clinical text. Each private answer checks access again. No images, symptoms, profile, question text, answers or doctor advice are attached. Access failure clears the context and replies; ending sharing makes a case unavailable. Previously displayed status is a dated snapshot: ask again or open the case to recheck. Changing or removing a selection clears the thread. Clear chat removes the selection; reload, navigation or sign-out discards it. Chat does not diagnose, prescribe, send messages, book, cancel or mark feedback as read. Follow the destination page’s confirmations and unsaved-change warnings. Don’t enter passwords or reset links.</p></details>
      </form>
    </dialog>, document.body);
}
