import { useSyncExternalStore } from "react";

const preference =
  typeof window === "undefined"
    ? null
    : window.matchMedia("(prefers-reduced-motion: reduce)");
const subscribe = (notify: () => void) => {
  preference?.addEventListener("change", notify);
  return () => preference?.removeEventListener("change", notify);
};
/** Keep mounted screens in sync when the operating-system preference changes. */
export function useMotionPreference() {
  return useSyncExternalStore(
    subscribe,
    () => preference?.matches ?? true,
    () => true,
  );
}
