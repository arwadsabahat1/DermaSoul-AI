import { type FormEvent, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { AccountAccessCard } from "../components/AccountAccessCard";
import { Button } from "../components/ui/Button";
import { StateBanner } from "../components/ui/StateBanner";
import { fetchAuthOptions, requestPasswordReset } from "../api/accountAccess";
import { getApiErrorMessage } from "../lib/errors";

export function ForgotPasswordPage() {
  const location = useLocation();
  const [email, setEmail] = useState((location.state as { email?: string } | null)?.email ?? "");
  const [available, setAvailable] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    let cancelled = false;
    void fetchAuthOptions().then((options) => {
      if (!cancelled) setAvailable(options.password_reset_enabled);
    }).catch(() => {
      // The submit endpoint still provides a useful error if the availability lookup failed.
      if (!cancelled) setAvailable(true);
    });
    return () => { cancelled = true; };
  }, []);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setMessage(await requestPasswordReset(email.trim()));
    } catch (failure) {
      setError(getApiErrorMessage(failure, "Could not request a reset link. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AccountAccessCard title="Forgot your password?" description="Enter your account email and we’ll send a link to choose a new password.">
      {message ? (
        <StateBanner tone="success">{message} Check your inbox and spam folder.</StateBanner>
      ) : (
        <form onSubmit={(event) => void handleSubmit(event)} className="space-y-5">
          {available === false ? <StateBanner>Password reset by email is temporarily unavailable. Please try again later.</StateBanner> : null}
          {error ? <StateBanner tone="error">{error}</StateBanner> : null}
          <label className="block text-sm font-medium text-forest-900/80">
            Email
            <input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)}
              className="mt-1.5 w-full rounded-2xl ds-input px-4 py-3 text-forest-900 outline-none ring-forest-900/10 focus:ring-2" />
          </label>
          <Button type="submit" className="w-full" loading={busy || available === null} disabled={available === false}>Send reset link</Button>
        </form>
      )}
    </AccountAccessCard>
  );
}
