import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

/** One native modal: background inert, Escape, focus trap and restored trigger. */
export function ClinicDialog({ title, viewKey, headingDetails, children, onClose, wide = false }: { title: string; viewKey?: string; headingDetails?: ReactNode; children: ReactNode; onClose: () => void; wide?: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const initialFocus = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const element = dialog.current;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    element?.showModal();
    document.body.style.overflow = "hidden";
    initialFocus.current?.focus();
    return () => {
      element?.close();
      document.body.style.overflow = overflow;
      if (previous?.isConnected) previous.focus();
    };
  }, []);
  useEffect(() => {
    // Switching from comparison to a clinic stays within this one modal.
    if (dialog.current) dialog.current.scrollTop = 0;
    initialFocus.current?.focus();
  }, [title, viewKey]);
  return createPortal(
    <dialog ref={dialog} className={`ds-clinic-dialog${wide ? " ds-clinic-dialog--wide" : ""}`} aria-labelledby="clinic-dialog-title" onCancel={event => { event.preventDefault(); onClose(); }} onClick={event => {
      if (event.target !== event.currentTarget) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) onClose();
    }}>
      <header className="ds-clinic-dialog-head">
        <div><p className="ds-eyebrow">DermaSoul / local care</p><h2 id="clinic-dialog-title">{title}</h2>{headingDetails}</div>
        <button ref={initialFocus} type="button" className="ds-icon-button" aria-label="Close clinic dialog" onClick={onClose}><X aria-hidden="true" /></button>
      </header>
      {children}
    </dialog>, document.body,
  );
}
