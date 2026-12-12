import { useEffect, useRef, useState } from "react";
import { useMotionPreference } from "./useMotionPreference";

/** Decorative desktop animation pauses offscreen, in hidden tabs, or by preference. */
export function useArtworkMotion(paused = false) {
  const ref = useRef<HTMLDivElement>(null);
  const reduced = useMotionPreference();
  const [running, setRunning] = useState(false);
  useEffect(() => {
    const element = ref.current;
    const desktop = window.matchMedia("(min-width: 768px) and (pointer: fine)");
    const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection;
    let visible = false;
    const synchronize = () => setRunning(Boolean(element && visible && desktop.matches && !document.hidden && !reduced && !paused && !connection?.saveData));
    const observer = new IntersectionObserver(entries => {
      visible = Boolean(entries[0]?.isIntersecting);
      synchronize();
    });
    if (element) observer.observe(element);
    desktop.addEventListener("change", synchronize);
    document.addEventListener("visibilitychange", synchronize);
    synchronize();
    return () => {
      observer.disconnect();
      desktop.removeEventListener("change", synchronize);
      document.removeEventListener("visibilitychange", synchronize);
    };
  }, [paused, reduced]);
  return { ref, running };
}
