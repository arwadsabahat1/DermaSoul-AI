import { type FormEvent, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AccountAccessCard } from "../components/AccountAccessCard";
import { Button } from "../components/ui/Button";
import { StateBanner } from "../components/ui/StateBanner";
import { resetPassword } from "../api/accountAccess";
import { useAuth } from "../contexts/AuthContext";
import { getApiErrorMessage } from "../lib/errors";

export function ResetPasswordPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [token, setToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get("token") ?? "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [complete, setComplete] = useState(false);
  const { logout } = useAuth();

  useEffect(() => {
    // The email carries the token in a fragment, which never reaches HTTP access logs.
    // Remove it from the visible URL/history once captured in this page's memory.
    if (!location.hash) return;
    setToken(new URLSearchParams(location.hash.slice(1)).get("token") ?? "");
    setComplete(false);
    setError("");
    setPassword("");
    setConfirm("");
    navigate(location.pathname + location.search, { replace: true, state: location.state });
  }, [location.hash, location.pathname, location.search, location.state, navigate]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await resetPassword(token, password);
      await logout();
      setToken("");
      setPassword("");
      setConfirm("");
      setComplete(true);
    } catch (failure) {
      setError(getApiErrorMessage(failure, "Could not reset your password. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AccountAccessCard title={complete ? "Password updated" : "Choose a new password"}
      description={complete ? "Your previous sessions have ended. Sign in with your new password." : "Use at least 8 characters for your new password."}>
      {complete ? (
        <StateBanner tone="success">Your password has been reset successfully.</StateBanner>
      ) : !token ? (
        <StateBanner tone="error">This page needs the reset link from your email. <Link to="/forgot-password" className="font-medium underline">Request a new link</Link>.</StateBanner>
      ) : (
        <form onSubmit={(event) => void handleSubmit(event)} className="space-y-5">
          {error ? <StateBanner tone="error">{error}</StateBanner> : null}
          <label className="block text-sm font-medium text-forest-900/80">
            New password
            <input type="password" autoComplete="new-password" required minLength={8} maxLength={100}
              value={password} onChange={(event) => setPassword(event.target.value)}
              className="mt-1.5 w-full rounded-2xl ds-input px-4 py-3 text-forest-900 outline-none ring-forest-900/10 focus:ring-2" />
          </label>
          <label className="block text-sm font-medium text-forest-900/80">
            Confirm new password
            <input type="password" autoComplete="new-password" required minLength={8} maxLength={100}
              value={confirm} onChange={(event) => setConfirm(event.target.value)}
              className="mt-1.5 w-full rounded-2xl ds-input px-4 py-3 text-forest-900 outline-none ring-forest-900/10 focus:ring-2" />
          </label>
          <Button type="submit" className="w-full" loading={busy}>Reset password</Button>
          <p className="text-center text-sm"><Link to="/forgot-password" className="text-sage-700 underline">Request a new reset link</Link></p>
        </form>
      )}
    </AccountAccessCard>
  );
}
