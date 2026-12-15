import { type FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import toast from "react-hot-toast";
import { AuthLayout } from "../components/layout/AuthLayout";
import { Button } from "../components/ui/Button";
import { useAuth } from "../contexts/AuthContext";
import { GoogleSignIn } from "../components/GoogleSignIn";

export function RegisterPage() {
  const { register, user, loading: authLoading } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!authLoading && user) {
      navigate("/app/analyze", { replace: true });
    }
  }, [authLoading, user, navigate]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (password.length < 8) {
      toast.error("Password must be at least 8 characters.");
      return;
    }
    if (password !== confirm) {
      toast.error("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await register(email.trim(), password);
      toast.success("Check your email for the next step.");
      navigate("/verify-email", { replace: true, state: { email: email.trim(), registrationRequested: true } });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Registration failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout eyebrow="Create an account" title="Join DermaSoul" description="Make space for a better understanding of your skin.">
        <p className="mb-5 text-sm leading-relaxed text-forest-900/80">
          Creating an account with email or Google means you agree to our{" "}
          <Link to="/terms" target="_blank" rel="noopener noreferrer" className="font-semibold underline underline-offset-4">Terms & conditions<span className="sr-only"> (opens in a new tab)</span></Link>.
          {" "}Read our <Link to="/privacy" target="_blank" rel="noopener noreferrer" className="font-semibold underline underline-offset-4">Privacy policy<span className="sr-only"> (opens in a new tab)</span></Link> to understand how we handle your information.
        </p>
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
            Password (8+ chars)
            <input
              autoComplete="new-password"
              required
              type="password"
              value={password}
              onChange={(ev) => setPassword(ev.target.value)}
              className="mt-1.5 w-full rounded-2xl ds-input px-4 py-3 outline-none ring-forest-900/10 transition focus:ring-2"
            />
          </label>
          <label className="block text-sm font-medium text-forest-900/80">
            Confirm password
            <input
              autoComplete="new-password"
              required
              type="password"
              value={confirm}
              onChange={(ev) => setConfirm(ev.target.value)}
              className="mt-1.5 w-full rounded-2xl ds-input px-4 py-3 outline-none ring-forest-900/10 transition focus:ring-2"
            />
          </label>
          <Button type="submit" className="w-full" loading={busy}>
            Create account
          </Button>
        </form>
        <GoogleSignIn disabled={busy} />
        <p className="mt-8 text-center text-sm text-forest-900/80">
          Already have an account?{" "}
          <Link to="/login" className="font-medium text-sage-700 hover:text-forest-900">
            Sign in
          </Link>
        </p>
    </AuthLayout>
  );
}
