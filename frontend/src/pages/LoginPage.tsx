import { type FormEvent, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import toast from "react-hot-toast";
import { AuthLayout } from "../components/layout/AuthLayout";
import { Button } from "../components/ui/Button";
import { useAuth } from "../contexts/AuthContext";
import { GoogleSignIn } from "../components/GoogleSignIn";
import { EmailVerificationRequiredError } from "../api/accountAccess";

export function LoginPage() {
  const { login, user, loading: authLoading } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/app/dashboard";

  useEffect(() => {
    if (!authLoading && user) {
      navigate(from, { replace: true });
    }
  }, [authLoading, user, from, navigate]);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await login(email.trim(), password);
      toast.success("Welcome back.");
      navigate(from, { replace: true });
    } catch (err) {
      if (err instanceof EmailVerificationRequiredError) {
        navigate("/verify-email", { state: { email: email.trim(), verificationRequired: true } });
        return;
      }
      toast.error(err instanceof Error ? err.message : "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout eyebrow="Welcome back" title="A little care starts here." description="Sign in to return to your assessments, conversations, and next steps.">
        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-5">
          <label className="block text-sm font-medium text-forest-900/80">
            Email
            <input
              autoComplete="email"
              required
              type="email"
              value={email}
              onChange={(ev) => setEmail(ev.target.value)}
              className="mt-1.5 w-full rounded-2xl ds-input px-4 py-3 text-forest-900 outline-none ring-forest-900/10 transition focus:ring-2"
            />
          </label>
          <label className="block text-sm font-medium text-forest-900/80">
            Password
            <input
              autoComplete="current-password"
              required
              type="password"
              value={password}
              onChange={(ev) => setPassword(ev.target.value)}
              className="mt-1.5 w-full rounded-2xl ds-input px-4 py-3 text-forest-900 outline-none ring-forest-900/10 transition focus:ring-2"
            />
          </label>
          <div className="text-right">
            <Link to="/forgot-password" state={{ email }} className="text-sm font-medium text-sage-700 hover:text-forest-900">
              Forgot password?
            </Link>
          </div>
          <Button type="submit" className="w-full" loading={busy}>
            Sign in securely
          </Button>
        </form>
        <GoogleSignIn destination={from} disabled={busy} />
        <p className="mt-8 text-center text-sm text-forest-900/80">
          New here?{" "}
          <Link to="/register" className="font-medium text-sage-700 hover:text-forest-900">
            Start an account
          </Link>
        </p>
    </AuthLayout>
  );
}
