import { useEffect, useRef } from "react";
import { animate } from "framer-motion";
import { useMotionPreference } from "../../hooks/useMotionPreference";

/** Decorative once-only counting for non-medical totals; accessible value is always exact. */
export function CountUp({ value }: { value: number }) {
  const element = useRef<HTMLSpanElement>(null);
  const played = useRef(false);
  const reduced = useMotionPreference();
  useEffect(() => {
    const target = element.current;
    if (!target) return;
    // A refresh may commit a new value before the previous effect cleans up.
    // Always restore the current value, even after the once-only animation.
    target.textContent = String(value);
    if (played.current || reduced || value <= 0 || document.hidden) return;
    let controls: ReturnType<typeof animate> | undefined;
    const finish = () => { controls?.stop(); target.textContent = String(value); };
    const visibility = () => { if (document.hidden) finish(); };
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting) || played.current) return;
      played.current = true;
      observer.disconnect();
      controls = animate(0, value, { duration: 0.65, ease: [0.22, 1, 0.36, 1],
        onUpdate: latest => { target.textContent = String(Math.round(latest)); },
        onComplete: finish });
    }, { threshold: 0.5 });
    observer.observe(target);
    document.addEventListener("visibilitychange", visibility);
    return () => { observer.disconnect(); document.removeEventListener("visibilitychange", visibility); finish(); };
  }, [value, reduced]);
  return <strong><span className="sr-only">{value}</span><span className="ds-count-value" aria-hidden="true" ref={element} style={{ minWidth: `${String(value).length}ch` }}>{value}</span></strong>;
}
