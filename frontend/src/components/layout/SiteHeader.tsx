import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import { LogOut, Menu, Search, X } from "lucide-react";
import { useAuth } from "../../contexts/AuthContext";
import { Brand } from "../ui/Brand";
export function SiteHeader({ mode }: { mode: "public" | "app" }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const reduced = useMotionPreference();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [q, setQ] = useState("");
  const searchInput = useRef<HTMLInputElement>(null);
  const searchToggle = useRef<HTMLButtonElement>(null);
  const menuToggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    setMobileOpen(false);
    setSearchOpen(false);
  }, [location.pathname, location.search]);
  useEffect(() => {
    if (searchOpen) searchInput.current?.focus();
  }, [searchOpen]);
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (searchOpen) {
        setSearchOpen(false);
        searchToggle.current?.focus();
      } else if (mobileOpen) {
        setMobileOpen(false);
        menuToggle.current?.focus();
      }
    };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [mobileOpen, searchOpen]);
  const links = [
    { to: "/", label: "Home", end: true },
    {
      to: user ? "/app/analyze" : "/login",
      label: "Skin analysis",
      state: user ? undefined : { from: "/app/analyze" },
    },
    { to: "/conditions", label: "Skin library" },
    { to: "/clinics", label: "Find a clinic" },
    { to: "/about", label: "About" },
    ...(mode === "app"
      ? [
          { to: "/app/consultations", label: "History" },
          { to: "/app/profile", label: "Profile" },
        ]
      : []),
  ];
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const value = q.trim();
    navigate(
      value ? `/conditions?search=${encodeURIComponent(value)}` : "/conditions",
    );
    setSearchOpen(false);
    setMobileOpen(false);
  };
  return (
    <header className="ds-header">
      <div className="ds-header-inner ds-glass">
        <Brand />
        <nav aria-label="Main navigation" className="ds-public-nav">
          {links.map((item) => (
            <NavLink
              key={item.label}
              to={item.to}
              end={item.end}
              state={item.state}
              aria-current={
                item.label === "Skin analysis" && !user ? false : "page"
              }
            >
              {({ isActive }) => <>
                {isActive && !(item.label === "Skin analysis" && !user) ? <motion.span
                  aria-hidden="true" className="ds-public-active" layoutId="public-active-nav"
                  transition={reduced ? { duration: 0 } : { type: "spring", stiffness: 420, damping: 38 }}
                /> : null}
                <span className="ds-public-nav-label">{item.label}</span>
              </>}
            </NavLink>
          ))}
        </nav>
        <div className="ds-header-actions">
          <button
            ref={searchToggle}
            type="button"
            className="ds-icon-button"
            aria-label={searchOpen ? "Close search" : "Search skin library"}
            aria-expanded={searchOpen}
            aria-controls="site-search"
            onClick={() => {
              setSearchOpen((v) => !v);
              setMobileOpen(false);
            }}
          >
            {searchOpen ? <X /> : <Search />}
          </button>
          {mode === "app" ? (
            <button
              className="ds-button ds-button--secondary"
              onClick={async () => {
                if (await logout()) navigate("/", { replace: true });
              }}
            >
              <LogOut />
              Log out
            </button>
          ) : user ? (
            <Link to="/app/dashboard" className="ds-button">
              Your dashboard
            </Link>
          ) : (
            <>
              <Link to="/login" className="ds-link ds-header-signin">
                Sign in
              </Link>
              <Link to="/register" className="ds-button">
                Get started
              </Link>
            </>
          )}
          <button
            ref={menuToggle}
            type="button"
            className="ds-icon-button ds-menu-toggle"
            aria-label={mobileOpen ? "Close menu" : "Open menu"}
            aria-expanded={mobileOpen}
            aria-controls="site-menu"
            onClick={() => {
              setMobileOpen((v) => !v);
              setSearchOpen(false);
            }}
          >
            {mobileOpen ? <X /> : <Menu />}
          </button>
        </div>
      </div>
      <AnimatePresence initial={false}>
        {searchOpen ? (
          <motion.div
            id="site-search"
            className="ds-search-panel ds-glass"
            initial={{ opacity: 0, y: reduced ? 0 : -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
          >
            <form role="search" onSubmit={submit}>
              <label className="sr-only" htmlFor="library-search">
                Search skin library
              </label>
              <input
                ref={searchInput}
                id="library-search"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Search conditions or symptoms"
              />
              <button className="ds-button" type="submit">
                Search
              </button>
            </form>
          </motion.div>
        ) : null}
      </AnimatePresence>
      {mobileOpen ? (
        <nav
          id="site-menu"
          aria-label="Mobile navigation"
          className="ds-mobile-menu ds-glass"
        >
          {links.map((item) => (
            <NavLink
              key={item.label}
              to={item.to}
              end={item.end}
              state={item.state}
              aria-current={
                item.label === "Skin analysis" && !user ? false : "page"
              }
              onClick={() => setMobileOpen(false)}
            >
              {item.label}
            </NavLink>
          ))}
          {user ? (
            <Link to="/app/dashboard" onClick={() => setMobileOpen(false)}>
              Your dashboard
            </Link>
          ) : (
            <>
              <Link to="/login" onClick={() => setMobileOpen(false)}>
                Sign in
              </Link>
              <Link to="/register" onClick={() => setMobileOpen(false)}>
                Create an account
              </Link>
            </>
          )}
        </nav>
      ) : null}
    </header>
  );
}
