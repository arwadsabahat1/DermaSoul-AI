import { Component, lazy, Suspense, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { useAuth } from "../../contexts/AuthContext";
import { AssistantOrb } from "./AssistantOrb";
import "../../styles/assistant.css";

const AssistantPanel = lazy(() => import("./AssistantPanel"));

/** A failed optional chunk must not take down the workspace or log draft text. */
class AssistantBoundary extends Component<{ children: ReactNode; open: boolean; onClose: () => void }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (!this.state.failed) return this.props.children;
    return this.props.open ? <div className="ds-assistant-loading" role="alert">
      <p>The assistant could not open. Your workspace is still available. Reload the page when convenient to try again.</p>
      <button type="button" onClick={this.props.onClose}>Dismiss</button>
    </div> : null;
  }
}

/** Local preview defaults on in development; production defaults off. No provider configured. */
export function AssistantLauncher({ isDoctor = false }: { isDoctor?: boolean }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  const enabled = import.meta.env.VITE_ASSISTANT_ENABLED === "true" ||
    (import.meta.env.DEV && import.meta.env.VITE_ASSISTANT_ENABLED !== "false");
  if (!enabled || !user || loading) return null;
  // Route/account boundaries discard drafts and context, including patient/doctor modes.
  const scope = `${user.id}:${user.role}:${isDoctor}:${location.pathname}:${location.search}:${location.hash}`;
  return <WorkspaceAssistant key={scope} isAdmin={user.role === "admin"} isDoctor={isDoctor} />;
}

function WorkspaceAssistant({ isAdmin, isDoctor }: { isAdmin: boolean; isDoctor: boolean }) {
  const [open, setOpen] = useState(false);
  const [activated, setActivated] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return <>
    <button ref={trigger} type="button" className="ds-assistant-launcher"
      aria-label="Open care assistant" aria-haspopup="dialog" aria-expanded={open}
      onClick={() => { setActivated(true); setOpen(true); }}>
      <AssistantOrb /><span className="ds-assistant-launcher-label">Care assistant</span>
    </button>
    {activated ? <AssistantBoundary open={open} onClose={() => { setOpen(false); trigger.current?.focus(); }}><Suspense fallback={open ? <span className="ds-assistant-loading" role="status">Opening assistant…</span> : null}>
      <AssistantPanel open={open} onClose={() => setOpen(false)} returnFocus={trigger} audience={{ isAdmin, isDoctor }} />
    </Suspense></AssistantBoundary> : null}
  </>;
}
