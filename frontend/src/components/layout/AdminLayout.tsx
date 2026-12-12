import { NavLink, Outlet } from "react-router-dom";
import { Shield } from "lucide-react";
import { motion } from "framer-motion";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import { RevealText } from "../ui/RevealText";

const LINKS = [
  { to: "/app/admin/stats", label: "Overview" },
  { to: "/app/admin/users", label: "Users & History" },
  { to: "/app/admin/products", label: "OTC Shelf" },
  { to: "/app/admin/dermatologists", label: "Dermatologists" },
  { to: "/app/admin/doctor-access", label: "Doctor access" },
  { to: "/app/admin/review-activity", label: "Review activity" },
  { to: "/app/admin/education", label: "Disease Library" },
] as const;

export function AdminLayout() {
  const reduced = useMotionPreference();
  return (
    <div className="ds-admin space-y-6">
      <section className="ds-admin-header rounded-3xl border border-card-border p-5 shadow-card md:p-7">
        <div className="flex items-center gap-2">
          <Shield className="h-5 w-5 text-teal-strong" />
          <p className="text-xs font-semibold uppercase tracking-[0.35em] text-teal-strong/70">Admin Studio</p>
        </div>
        <h1 className="mt-3 text-3xl text-forest-900" style={{ fontFamily: "var(--font-display)" }}>
          <RevealText>Platform operations and governance</RevealText>
        </h1>
        <p className="mt-2 max-w-3xl text-sm text-forest-900/80">
          Manage users, review high-risk consultations, maintain OTC shelf entries, curate dermatologist referrals, and update disease-library content.
        </p>
        <nav aria-label="Administration" className="ds-admin-nav mt-5 flex flex-wrap gap-2">
          {LINKS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className="ds-admin-tab rounded-xl px-4 py-2 text-sm font-semibold"
            >
              {({ isActive }) => <>
                {isActive ? <motion.span aria-hidden="true" className="ds-admin-active" layoutId="admin-active-nav"
                  transition={reduced ? { duration: 0 } : { type: "spring", stiffness: 420, damping: 38 }} /> : null}
                {item.label}
              </>}
            </NavLink>
          ))}
        </nav>
      </section>
      <Outlet />
    </div>
  );
}
