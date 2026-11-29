import { type FormEvent, useEffect, useRef, useState } from "react";
import axios from "axios";
import toast from "react-hot-toast";
import { motion } from "framer-motion";
import { api } from "../api/client";
import { fetchProfile, updateProfile } from "../api/profile";
import type { Profile } from "../types/models";
import { GlassCard } from "../components/ui/GlassCard";
import { Button } from "../components/ui/Button";
import { getApiErrorMessage } from "../lib/errors";
import { useAuth } from "../contexts/AuthContext";
import { useNavigate } from "react-router-dom";
import { SignedInDevices } from "../components/SignedInDevices";
import { StateBanner } from "../components/ui/StateBanner";
import { useUnsavedChanges } from "../contexts/DraftContext";
import { PageHeader } from "../components/ui/PageHeader";

const GENDERS = ["male", "female", "other", "prefer_not_to_say"] as const;

export function ProfilePage() {
  const { logout, user } = useAuth();
  const navigate = useNavigate();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const savedForm = useRef("");

  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [delPw, setDelPw] = useState("");
  const [pwBusy, setPwBusy] = useState(false);
  const [delBusy, setDelBusy] = useState(false);

  const [form, setForm] = useState({
    full_name: "",
    age: "" as string | number,
    gender: "",
    phone: "",
    known_allergies: "",
    medical_history: "",
    skin_concerns: "",
    current_products: "",
  });

  useEffect(() => {
    let cancelled = false;
    setLoading(true); setLoadError(null);
    void (async () => {
      try {
        const p = await fetchProfile();
        if (cancelled) return;
        setProfile(p);
        const loaded = {
          full_name: p.full_name ?? "",
          age: p.age ?? "",
          gender: p.gender ?? "",
          phone: p.phone ?? "",
          known_allergies: p.known_allergies ?? "",
          medical_history: p.medical_history ?? "",
          skin_concerns: p.skin_concerns ?? "",
          current_products: p.current_products ?? "",
        };
        savedForm.current = JSON.stringify(loaded);
        setForm(loaded);
      } catch (e) {
        if (!cancelled) setLoadError(getApiErrorMessage(e, "Your profile could not be loaded."));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [attempt]);
  useUnsavedChanges(Boolean(profile && JSON.stringify(form) !== savedForm.current) || Boolean(currentPw || newPw || delPw));

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!profile || conflict || saving) return;
    setSaving(true);
    try {
      const body: Record<string, unknown> = {
        full_name: form.full_name.trim() || null,
        phone: form.phone.trim() || null,
        known_allergies: form.known_allergies.trim() || null,
        medical_history: form.medical_history.trim() || null,
        skin_concerns: form.skin_concerns.trim() || null,
        current_products: form.current_products.trim() || null,
        gender: form.gender || null,
        age: form.age === "" ? null : Number(form.age),
      };
      const updated = await updateProfile(body, profile.revision);
      setProfile(updated);
      savedForm.current = JSON.stringify(form);
      toast.success("Profile updated.");
    } catch (e) {
      if (axios.isAxiosError(e) && [412, 428].includes(e.response?.status ?? 0)) {
        setConflict(true);
      } else {
        toast.error(getApiErrorMessage(e));
      }
    } finally {
      setSaving(false);
    }
  }

  async function handlePassword(e: FormEvent) {
    e.preventDefault();
    if (newPw.length < 8) {
      toast.error("New password needs at least 8 characters.");
      return;
    }
    setPwBusy(true);
    try {
      await api.post("/auth/change-password", {
        current_password: currentPw,
        new_password: newPw,
      });
      await logout();
      toast.success("Password updated. All sessions ended. Please sign in again.");
      setCurrentPw("");
      setNewPw("");
      navigate("/login", { replace: true });
    } catch (e) {
      toast.error(getApiErrorMessage(e));
    } finally {
      setPwBusy(false);
    }
  }

  async function handleDeleteAccount(e: FormEvent) {
    e.preventDefault();
    if (!window.confirm("Permanently delete your account and consultation images?")) {
      return;
    }
    setDelBusy(true);
    try {
      await api.post("/auth/delete-account", { password: delPw });
      await logout();
      toast.success("Account closed.");
      window.location.assign("/");
    } catch (e) {
      toast.error(getApiErrorMessage(e));
    } finally {
      setDelBusy(false);
    }
  }

  if (loading) {
    return <div className="flex min-h-[30vh] items-center justify-center text-forest-900/80">Loading your profile…</div>;
  }
  if (loadError || !profile) return <div className="mx-auto max-w-3xl space-y-4 py-8"><h1 className="ds-display text-3xl">My profile</h1><StateBanner tone="error">{loadError ?? "Your profile is unavailable."}</StateBanner><Button onClick={() => setAttempt(value => value + 1)}>Try again</Button></div>;

  return (
    <div className="mx-auto max-w-3xl space-y-10 pb-16">
      <PageHeader eyebrow="Profile & safeguards" title="My profile" description="Your details, preferences and account security. You choose what to share." />

      <SignedInDevices />
      {conflict ? <StateBanner tone="error"><div>Your profile changed in another tab or device. Your unsaved edits are still here. Load the latest profile before saving.</div>
        <Button variant="secondary" className="mt-3" onClick={() => {
          if (window.confirm("Load the latest saved profile? This will replace your unsaved profile edits.")) {
            setConflict(false); setAttempt(value => value + 1);
          }
        }}>Load latest profile</Button>
      </StateBanner> : null}
      <motion.form
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        onSubmit={(e) => void handleSave(e)}
        className="space-y-8"
      >
        <fieldset disabled={saving} className="contents">
        <GlassCard>
          <h2 className="text-lg font-medium">Identity</h2>
          <p className="text-sm text-forest-900/80">{user?.email}</p>
          <div className="mt-6 grid gap-5 md:grid-cols-2">
            <label className="text-sm md:col-span-2">
              Full name
              <input
                value={form.full_name}
                onChange={(ev) => setForm((s) => ({ ...s, full_name: ev.target.value }))}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-2.5 outline-none focus:ring-2"
              />
            </label>
            <label className="text-sm">
              Age
              <input
                type="number"
                min={1}
                max={120}
                value={form.age}
                onChange={(ev) => setForm((s) => ({ ...s, age: ev.target.value }))}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-2.5 outline-none focus:ring-2"
              />
            </label>
            <label className="text-sm">
              Gender
              <select
                value={form.gender}
                onChange={(ev) => setForm((s) => ({ ...s, gender: ev.target.value }))}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-2.5 outline-none focus:ring-2"
              >
                <option value="">Prefer not to say</option>
                {GENDERS.map((g) => (
                  <option key={g} value={g}>
                    {g.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm md:col-span-2">
              Phone
              <input
                value={form.phone}
                onChange={(ev) => setForm((s) => ({ ...s, phone: ev.target.value }))}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-2.5 outline-none focus:ring-2"
              />
            </label>
          </div>
        </GlassCard>

        <GlassCard>
          <h2 className="text-lg font-medium">Clinical-adjacent context</h2>
          <div className="mt-6 space-y-5">
            <label className="block text-sm">
              Known allergies
              <textarea
                value={form.known_allergies}
                onChange={(ev) => setForm((s) => ({ ...s, known_allergies: ev.target.value }))}
                rows={3}
                maxLength={1000}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-3 outline-none focus:ring-2"
              />
            </label>
            <label className="block text-sm">
              Ongoing concerns
              <textarea
                value={form.skin_concerns}
                onChange={(ev) => setForm((s) => ({ ...s, skin_concerns: ev.target.value }))}
                rows={3}
                maxLength={1000}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-3 outline-none focus:ring-2"
              />
            </label>
            <label className="block text-sm">
              Medical history
              <textarea
                value={form.medical_history}
                onChange={(ev) => setForm((s) => ({ ...s, medical_history: ev.target.value }))}
                rows={4}
                maxLength={2000}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-3 outline-none focus:ring-2"
              />
            </label>
            <label className="block text-sm">
              Current skincare products
              <textarea
                value={form.current_products}
                onChange={(ev) => setForm((s) => ({ ...s, current_products: ev.target.value }))}
                rows={3}
                maxLength={1000}
                className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-3 outline-none focus:ring-2"
              />
            </label>
          </div>
          <div className="mt-8 flex justify-end">
            <Button type="submit" loading={saving} disabled={conflict}>
              Save profile
            </Button>
          </div>
        </GlassCard>
        </fieldset>
      </motion.form>

      <GlassCard>
        <h2 className="text-lg font-medium">Credentials</h2>
        <form onSubmit={(e) => void handlePassword(e)} className="mt-6 space-y-4">
          <label className="block text-sm">
            Current password
            <input
              type="password"
              required
              value={currentPw}
              onChange={(e) => setCurrentPw(e.target.value)}
              className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-2.5 outline-none focus:ring-2"
            />
          </label>
          <label className="block text-sm">
            New password
            <input
              type="password"
              required
              minLength={8}
              value={newPw}
              onChange={(e) => setNewPw(e.target.value)}
              className="mt-2 w-full rounded-2xl border border-card-border bg-page px-4 py-2.5 outline-none focus:ring-2"
            />
          </label>
          <Button type="submit" variant="secondary" loading={pwBusy}>
            Update password
          </Button>
        </form>
      </GlassCard>

      <GlassCard className="border-red-200/60 bg-red-50/30">
        <h2 className="text-lg font-medium text-red-900">Delete account</h2>
        <p className="mt-2 text-sm text-red-900/70">
          Deletes your account, profile, consultation records, and stored analysis images.
        </p>
        <form onSubmit={(e) => void handleDeleteAccount(e)} className="mt-6 space-y-4">
          <label className="block text-sm text-red-900">
            Confirm with password
            <input
              type="password"
              required
              value={delPw}
              onChange={(e) => setDelPw(e.target.value)}
              className="mt-2 w-full rounded-2xl border border-red-200/60 bg-white px-4 py-2.5 outline-none focus:ring-2 focus:ring-red-400"
            />
          </label>
          <Button type="submit" variant="danger" loading={delBusy}>
            Delete account forever
          </Button>
        </form>
      </GlassCard>
    </div>
  );
}
