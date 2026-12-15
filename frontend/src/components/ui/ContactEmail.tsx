import { useEffect, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";
import { SUPPORT_EMAIL } from "../../constants/site";

export function ContactEmail() {
  const [status, setStatus] = useState<"idle" | "copied" | "error">("idle");
  const mounted = useRef(false);
  const timeout = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; clearTimeout(timeout.current); };
  }, []);
  async function copy() {
    clearTimeout(timeout.current);
    try {
      await navigator.clipboard.writeText(SUPPORT_EMAIL);
      if (!mounted.current) return;
      setStatus("copied");
      timeout.current = setTimeout(() => setStatus("idle"), 2500);
    } catch {
      if (mounted.current) setStatus("error");
    }
  }
  return <div className="ds-contact-email">
    <div className="ds-contact-email-row">
      <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>
      <button type="button" onClick={() => void copy()} aria-label={status === "copied" ? "Email address copied" : "Copy email address"} title={status === "copied" ? "Copied" : "Copy email address"}>
        {status === "copied" ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
        {status === "copied" ? <span className="ds-contact-copy-label">Copied</span> : null}
      </button>
    </div>
    <span className={status === "error" ? "ds-contact-feedback" : "sr-only"} role="status">{status === "copied" ? "Email address copied to clipboard." : status === "error" ? "Could not copy. Select the email address to copy it manually." : ""}</span>
  </div>;
}
