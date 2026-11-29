import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AccountAccessCard } from "../components/AccountAccessCard";
import { Button } from "../components/ui/Button";
import { StateBanner } from "../components/ui/StateBanner";
import { requestEmailVerification, verifyEmail } from "../api/accountAccess";
import { useAuth } from "../contexts/AuthContext";
import { getApiErrorMessage } from "../lib/errors";

export function VerifyEmailPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, refreshUser } = useAuth();
  const state = location.state as { email?: string; registrationRequested?: boolean; verificationRequired?: boolean } | null;
  const [token, setToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get("token") ?? "");
  const [email, setEmail] = useState(state?.email ?? user?.email ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [complete, setComplete] = useState(false);
  const [cooldownUntil, setCooldownUntil] = useState(0);
  const [remaining, setRemaining] = useState(0);
  const alreadyVerified = Boolean(user?.email_verified && !token);

  useEffect(() => {
    if (!location.hash) return;
    setToken(new URLSearchParams(location.hash.slice(1)).get("token") ?? "");
    setComplete(false); setError(""); setMessage("");
    navigate(location.pathname + location.search, { replace: true, state: location.state });
  }, [location.hash, location.pathname, location.search, location.state, navigate]);
  useEffect(() => {
    if (user?.email) setEmail(current => current || user.email);
  }, [user?.email]);
  useEffect(() => {
    const update = () => setRemaining(Math.max(0, Math.ceil((cooldownUntil - Date.now()) / 1000)));
    update();
    if (!cooldownUntil) return;
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownUntil]);

  async function confirm() {
    if (busy || !token) return;
    setBusy(true); setError("");
    try {
      setMessage(await verifyEmail(token)); setToken(""); setComplete(true);
      if (user) await refreshUser().catch(() => {});
    } catch (failure) {
      setError(getApiErrorMessage(failure, "Could not verify your email. Please request a new link."));
    } finally { setBusy(false); }
  }
  async function resend(event: FormEvent) {
    event.preventDefault();
    if (busy || remaining > 0) return;
    setBusy(true); setError(""); setMessage("");
    try {
      setMessage(await requestEmailVerification(email.trim()));
      setCooldownUntil(Date.now() + 60_000);
    } catch (failure) {
      setError(getApiErrorMessage(failure, "Could not request a verification email."));
    } finally { setBusy(false); }
  }
  return <AccountAccessCard title={complete || alreadyVerified ? "Email verified" : token ? "Confirm your email" : "Check your email"}
    description={complete || alreadyVerified ? "Your email address has been confirmed." : token ? "Confirm only if you created this DermaSoul account or requested this link." : "Open the verification link in your email, then select Verify email. Check your spam folder too."}>
    {error ? <StateBanner tone="error">{error}</StateBanner> : null}
    {message ? <StateBanner className="mb-4" tone={complete ? "success" : "info"}>{message}</StateBanner> : null}
    {complete || alreadyVerified ? <p><Link to={user ? "/app/dashboard" : "/login"} className="font-semibold text-teal-deep underline">{user ? "Back to dashboard" : "Sign in"}</Link></p> : <>
      {state?.registrationRequested ? <p className="mb-4 text-sm">If this address needs verification, check your email for a link. Already have an account? <Link to="/login" className="font-semibold underline">Sign in</Link> or <Link to="/forgot-password" className="font-semibold underline">reset your password</Link>.</p> : null}
      {state?.verificationRequired ? <p className="mb-4 text-sm">Your account needs email verification before you can sign in.</p> : null}
      {token ? <div className="mb-6"><Button className="w-full" loading={busy} onClick={() => void confirm()}>Verify email</Button><p className="mt-3 text-xs text-forest-900/80">This confirms the account associated with the link. It does not sign you in or change your password.</p></div> : null}
      <form onSubmit={event => void resend(event)} className="space-y-4">
        <label className="block text-sm font-medium">Email address<input type="email" autoComplete="email" required maxLength={255} value={email} disabled={busy}
          onChange={event => setEmail(event.target.value)} className="mt-2 w-full rounded-xl border border-card-border bg-white p-3" /></label>
        <Button type="submit" variant="secondary" className="w-full" loading={busy} disabled={remaining > 0}>{remaining > 0 ? `Try again in ${remaining}s` : "Send verification link"}</Button>
      </form>
      <p className="mt-5 text-sm text-forest-900/80">Verification links expire. When a new link is sent, it replaces the previous one. Google sign-in can confirm a verified Gmail or Google Workspace address.</p>
      {user ? <p className="mt-5 text-sm"><Link to="/app/dashboard" className="font-semibold text-teal-deep underline">Back to dashboard</Link></p> : null}
    </>}
  </AccountAccessCard>;
}
