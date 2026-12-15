import { useLayoutEffect, useRef } from "react";
import { useLocation, useNavigationType } from "react-router-dom";

const positions = new Map<string, number>();
function pageTitle(path: string) {
  if (/^\/app\/admin/.test(path)) return "Administration";
  if (/^\/app\/reviews\//.test(path)) return "Case details";
  if (/^\/app\/consultations\/.*\/faq/.test(path))
    return "Assessment questions";
  if (/^\/app\/consultations\//.test(path)) return "Assessment details";
  if (/^\/conditions\//.test(path)) return "Skin library article";
  const titles: Record<string, string> = {
    "/": "Skin insights and care",
    "/about": "About",
    "/privacy": "Privacy policy",
    "/terms": "Terms & conditions",
    "/conditions": "Skin library",
    "/login": "Sign in",
    "/register": "Create an account",
    "/forgot-password": "Forgot password",
    "/reset-password": "Reset password",
    "/verify-email": "Verify email",
    "/app/dashboard": "My dashboard",
    "/app/analyze": "Skin analysis",
    "/app/profile": "My profile",
    "/app/consultations": "Assessment history",
    "/app/reviews": "Dermatologist reviews",
    "/app/appointments": "Appointments",
    "/app/notifications": "Notifications",
    "/app/products": "Skincare products",
    "/app/doctors": "Dermatologist directory",
  };
  return titles[path] ?? "Your care space";
}

export function RouteScroll() {
  const { pathname, hash, key } = useLocation();
  const navigation = useNavigationType();
  const previous = useRef<string | null>(null);
  useLayoutEffect(() => {
    const changedPage =
      previous.current !== null && previous.current !== pathname;
    const firstPage = previous.current === null;
    previous.current = pathname;
    document.title = `${pageTitle(pathname)} | DermaSoul`;
    if (!hash && (changedPage || firstPage))
      window.scrollTo({
        top: navigation === "POP" ? (positions.get(key) ?? 0) : 0,
        left: 0,
        behavior: "instant",
      });
    const remember = () => {
      positions.set(key, window.scrollY);
      if (positions.size > 100)
        positions.delete(positions.keys().next().value!);
    };
    window.addEventListener("scroll", remember, { passive: true });
    let observer: MutationObserver | undefined;
    if (changedPage && !hash) {
      const focusHeading = () => {
        const heading = document.querySelector<HTMLElement>("main h1");
        if (!heading || !heading.getClientRects().length) return false;
        heading.tabIndex = -1;
        heading.focus({ preventScroll: true });
        return true;
      };
      if (!focusHeading()) {
        observer = new MutationObserver(() => {
          if (focusHeading()) observer?.disconnect();
        });
        observer.observe(document.body, { subtree: true, childList: true });
      }
    }
    return () => {
      window.removeEventListener("scroll", remember);
      observer?.disconnect();
    };
  }, [pathname, hash, key, navigation]);
  return null;
}
