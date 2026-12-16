import {
  Outlet,
  NavLink,
  Link,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { useCallback, useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import {
  BookOpen,
  Bell,
  CalendarDays,
  ChevronRight,
  ClipboardList,
  FlaskConical,
  Home,
  LogOut,
  MailCheck,
  MapPin,
  Menu,
  Shield,
  Sparkles,
  Stethoscope,
  User2,
  X,
} from "lucide-react";
import { useAuth } from "../../contexts/AuthContext";
import { WorkspaceFooter } from "./SiteFooter";
import { Brand } from "../ui/Brand";
import { reviewWorkspace } from "../../api/doctorReviews";
import { useLiveResource } from "../../hooks/useLiveResource";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import { AssistantLauncher } from "../assistant/AssistantLauncher";

type AppNavItem = {
  to: string;
  label: string;
  icon: typeof Home;
  count?: number;
};

export function AppShell() {
  const reduced = useMotionPreference();
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const loadWorkspace = useCallback(() => reviewWorkspace(), [user?.id]);
  const { data: workspace } = useLiveResource(loadWorkspace);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuTrigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname, location.search]);
  useEffect(() => {
    if (!menuOpen) return;
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
        menuTrigger.current?.focus();
      }
    };
    const desktop = window.matchMedia("(min-width: 768px)");
    const closeOnDesktop = () => {
      if (desktop.matches) setMenuOpen(false);
    };
    document.addEventListener("keydown", escape);
    desktop.addEventListener("change", closeOnDesktop);
    return () => {
      document.removeEventListener("keydown", escape);
      desktop.removeEventListener("change", closeOnDesktop);
    };
  }, [menuOpen]);

  const navItems: AppNavItem[] = [
    { to: "/app/dashboard", label: "Dashboard", icon: Home },
    { to: "/app/analyze", label: "New analysis", icon: Sparkles },
    {
      to: "/app/consultations",
      label: "Assessment history",
      icon: ClipboardList,
    },
    { to: "/app/reviews", label: "My reviews", icon: Stethoscope },
    { to: "/app/appointments", label: "Appointments", icon: CalendarDays },
    { to: "/app/doctors", label: "Dermatologists", icon: Stethoscope },
    { to: "/app/clinics", label: "Find a clinic", icon: MapPin },
    {
      to: "/app/notifications",
      label: "Notifications",
      icon: Bell,
      count: workspace?.unread_count,
    },
    { to: "/conditions", label: "Skin library", icon: BookOpen },
    { to: "/app/products", label: "OTC shelf", icon: FlaskConical },
    { to: "/app/profile", label: "My profile", icon: User2 },
  ];
  if (workspace?.doctor)
    navItems.push({
      to: "/app/reviews?inbox=1",
      label: "Doctor inbox",
      icon: Stethoscope,
    });
  if (user?.role === "admin")
    navItems.push({ to: "/app/admin/stats", label: "Admin", icon: Shield });
  const isInbox = new URLSearchParams(location.search).get("inbox") === "1";
  const active = (to: string, isActive: boolean) =>
    to.startsWith("/app/reviews")
      ? isActive && to.includes("?inbox=1") === isInbox
      : isActive;
  const activeTitle =
    location.pathname === "/app/reviews" && isInbox
      ? "Doctor inbox"
      : (navItems.find(
          (item) =>
            location.pathname === item.to ||
            location.pathname.startsWith(`${item.to}/`),
        )?.label ?? "Your workspace");
  const signOut = async () => {
    if (await logout()) navigate("/", { replace: true });
  };
  const renderNav = (prefix: string) =>
    navItems.map((item) => (
      <NavLink
        key={item.to}
        to={item.to}
        className={({ isActive }) =>
          `ds-nav-item${active(item.to, isActive) ? " active" : ""}`
        }
        aria-current={
          item.to.startsWith("/app/reviews")
            ? location.pathname.startsWith("/app/reviews") &&
              item.to.includes("?inbox=1") === isInbox
              ? "page"
              : false
            : undefined
        }
      >
        {({ isActive }) => (
          <>
            {active(item.to, isActive) && (
              <motion.div
                layoutId={`${prefix}-active-nav`}
                className="ds-active-nav"
                transition={reduced ? { duration: 0 } : { type: "spring", stiffness: 400, damping: 36 }}
              />
            )}
            <item.icon aria-hidden="true" />
            <span>{item.label}</span>
            {!!item.count && (
              <span
                className="ds-nav-count"
                aria-label={`${item.count} unread`}
              >
                {item.count}
              </span>
            )}
          </>
        )}
      </NavLink>
    ));
  // Directory additions must not shift the fixed mobile destinations.
  const mobileItems = [
    "/app/dashboard", "/app/analyze", "/app/consultations", "/app/reviews", "/app/profile",
  ].map((to) => navItems.find((item) => item.to === to)!);

  return (
    <div className="ds-app">
      <a className="ds-skip" href="#main-content">
        Skip to content
      </a>
      <aside className="ds-sidebar">
        <Brand />
        <p className="ds-eyebrow">Your care space</p>
        <nav aria-label="Workspace" className="ds-side-nav">
          {renderNav("sidebar")}
        </nav>
        <div className="ds-sidebar-account">
          <span className="ds-avatar" aria-hidden="true">
            {user?.email?.[0]?.toUpperCase()}
          </span>
          <div>
            <p title={user?.email}>{user?.email}</p>
            <small>{user?.role}</small>
          </div>
        </div>
        <button className="ds-sidebar-logout" onClick={signOut}>
          <LogOut aria-hidden="true" />
          Log out
        </button>
      </aside>
      <div className="ds-app-body">
        <header className="ds-app-topbar">
          <div className="ds-breadcrumb">
            <span>Your care space</span>
            <ChevronRight aria-hidden="true" />
            <strong>{activeTitle}</strong>
          </div>
          <Brand className="ds-mobile-brand" />
          <div className="ds-app-top-actions">
            <span className="ds-top-date">
              {new Date().toLocaleDateString([], {
                weekday: "long",
                month: "short",
                day: "numeric",
              })}
            </span>
            <Link
              to="/app/notifications"
              className="ds-icon-button relative"
              aria-label={`Notifications${workspace?.unread_count ? `, ${workspace.unread_count} unread` : ""}`}
            >
              <Bell size={19} />
              {!!workspace?.unread_count && (
                <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-teal ring-2 ring-white" />
              )}
            </Link>
            <Link
              to="/app/profile"
              className="ds-avatar"
              aria-label="My profile"
            >
              {user?.email?.[0]?.toUpperCase()}
            </Link>
            <button
              ref={menuTrigger}
              className="ds-icon-button md:!hidden"
              aria-label={
                menuOpen ? "Close workspace menu" : "Open workspace menu"
              }
              aria-controls="workspace-mobile-menu"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen(!menuOpen)}
            >
              {menuOpen ? <X size={20} /> : <Menu size={20} />}
            </button>
          </div>
        </header>
        {menuOpen && (
          <motion.div
            id="workspace-mobile-menu"
            className="ds-app-mobile-menu ds-glass"
            initial={reduced ? false : { opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: reduced ? 0 : 0.18 }}
          >
            <nav aria-label="All workspace pages">
              {renderNav("mobile-menu")}
            </nav>
            <button className="ds-sidebar-logout" onClick={signOut}>
              <LogOut />
              Log out
            </button>
          </motion.div>
        )}
        <main id="main-content" tabIndex={-1} className="ds-app-main">
          {user && !user.email_verified && (
            <div role="status" className="ds-verification-banner">
              <MailCheck aria-hidden="true" />
              <span>Confirm your email to help protect your account.</span>
              <Link to="/verify-email" state={{ email: user.email }}>
                Verify email
              </Link>
            </div>
          )}
          <Outlet key={user?.id} />
        </main>
        <WorkspaceFooter />
      </div>
      <nav className="ds-bottom-nav" aria-label="Quick navigation">
        {mobileItems.map((item, index) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) =>
              active(item.to, isActive) ? "active" : ""
            }
          >
            {({ isActive }) => (
              <>
                {active(item.to, isActive) && (
                  <motion.div
                    layoutId="dock-active-nav"
                    className="ds-active-nav"
                    transition={reduced ? { duration: 0 } : undefined}
                  />
                )}
                <item.icon aria-hidden="true" />
                <span>
                  {["Home", "Analyze", "History", "Reviews", "Profile"][index]}
                </span>
              </>
            )}
          </NavLink>
        ))}
      </nav>
      <AssistantLauncher isDoctor={Boolean(workspace?.doctor)} />
    </div>
  );
}
