import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import toast from "react-hot-toast";
import { createGoogleChallenge, fetchAuthOptions, GooglePasswordRequiredError } from "../api/accountAccess";
import { useAuth } from "../contexts/AuthContext";
import { getApiErrorMessage } from "../lib/errors";
import { loadGoogleIdentity } from "../lib/googleIdentity";
import { Button } from "./ui/Button";

export function GoogleSignIn({ destination = "/app/analyze", disabled = false }: { destination?: string; disabled?: boolean }) {
  const { loginWithGoogle } = useAuth();
  const navigate = useNavigate();
  const container = useRef<HTMLDivElement>(null);
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  const [state, setState] = useState<"loading" | "ready" | "unavailable" | "error" | "signing_in" | "confirm_password">("loading");
  const pending = useRef<{ credential: string; nonce: string; verifier: string } | null>(null);
  const [existingPassword, setExistingPassword] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    async function initialize() {
      setState("loading");
      if (container.current) container.current.replaceChildren();
      try {
        const options = await fetchAuthOptions();
        if (cancelled) return;
        if (!options.google_client_id) {
          setState("unavailable");
          return;
        }
        const identity = await loadGoogleIdentity();
        if (cancelled) return;
        const { nonce, verifier } = await createGoogleChallenge();
        if (cancelled || !container.current) return;
        identity.initialize({
          client_id: options.google_client_id, nonce, auto_select: false,
          callback: ({ credential }) => {
            if (cancelled || disabledRef.current) return;
            setState("signing_in");
            pending.current = { credential, nonce, verifier };
            void loginWithGoogle(credential, nonce, verifier).then(() => {
              if (cancelled) return;
              toast.success("Welcome to DermaSoul.");
              navigate(destination, { replace: true });
            }).catch((error: unknown) => {
              if (cancelled) return;
              setMessage(getApiErrorMessage(error, "Google sign-in failed. Please try again."));
              setState(error instanceof GooglePasswordRequiredError ? "confirm_password" : "error");
            });
          },
        });
        identity.renderButton(container.current, {
          type: "standard", theme: "outline", size: "large", text: "continue_with", shape: "pill",
          width: Math.min(300, Math.max(200, container.current.parentElement?.clientWidth ?? 300)),
        });
        setState("ready");
      } catch (error) {
        if (!cancelled) {
          setMessage(getApiErrorMessage(error, "Google sign-in is temporarily unavailable."));
          setState("error");
        }
      }
    }
    void initialize();
    return () => { cancelled = true; };
  }, [attempt, destination, loginWithGoogle, navigate]);

  async function confirmPassword(event: FormEvent) {
    event.preventDefault();
    if (!pending.current) return;
    setConfirming(true);
    try {
      const { credential, nonce, verifier } = pending.current;
      await loginWithGoogle(credential, nonce, verifier, existingPassword);
      setExistingPassword("");
      pending.current = null;
      navigate(destination, { replace: true });
    } catch (error) {
      setMessage(getApiErrorMessage(error, "Could not connect Google. Please try again."));
    } finally {
      setConfirming(false);
    }
  }

  return (
    <div className="mt-6 text-center">
      <div className="mb-5 flex items-center gap-3 text-xs text-forest-900/80">
        <span className="h-px flex-1 bg-forest-900/10" />or<span className="h-px flex-1 bg-forest-900/10" />
      </div>
      <div
        ref={container}
        className={`flex justify-center ${state !== "ready" ? "hidden" : ""} ${disabled ? "pointer-events-none opacity-50" : ""}`}
        aria-hidden={state !== "ready" || disabled}
        inert={disabled || state !== "ready"}
      />
      {state === "loading" ? <p role="status" className="text-sm text-forest-900/80">Loading Google sign-in…</p> : null}
      {state === "signing_in" ? <p role="status" className="text-sm text-forest-900/80">Signing in with Google…</p> : null}
      {state === "unavailable" ? (
        <>
          <Button variant="secondary" className="w-full" disabled>Continue with Google</Button>
          <p className="mt-2 text-xs text-forest-900/80">Google sign-in is not available yet.</p>
        </>
      ) : null}
      {state === "error" ? (
        <div role="alert" className="text-sm text-forest-900/80">
          <p>{message}</p>
          <button type="button" onClick={() => setAttempt((value) => value + 1)} className="mt-2 font-medium text-sage-700 underline">Try Google again</button>
        </div>
      ) : null}
      {state === "confirm_password" ? (
        <form onSubmit={(event) => void confirmPassword(event)} className="space-y-3 rounded-2xl bg-white/50 p-4 text-left">
          <p role="status" className="text-sm text-forest-900/80">{message}</p>
          <label className="block text-sm font-medium text-forest-900/80">
            DermaSoul password
            <input data-google-password type="password" autoComplete="current-password" required maxLength={100}
              value={existingPassword} onChange={(event) => setExistingPassword(event.target.value)}
              className="mt-1.5 w-full rounded-xl border border-forest-900/10 bg-white/80 px-3 py-2.5 outline-none focus:ring-2 focus:ring-forest-900/10" />
          </label>
          <Button type="submit" className="w-full" loading={confirming} disabled={disabled}>Confirm and connect Google</Button>
          <div className="flex justify-between gap-3 text-xs">
            <Link to="/forgot-password" className="text-sage-700 underline">Forgot password?</Link>
            <button type="button" disabled={confirming} onClick={() => {
              pending.current = null; setExistingPassword(""); setAttempt((value) => value + 1);
            }} className="text-forest-900/80 underline">Cancel</button>
          </div>
        </form>
      ) : null}
    </div>
  );
}
