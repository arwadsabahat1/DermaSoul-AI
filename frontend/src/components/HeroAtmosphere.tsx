import { useEffect, type CSSProperties } from "react";
import { useArtworkMotion } from "../hooks/useArtworkMotion";

const points = [[13, 18], [76, 11], [91, 36], [24, 69], [65, 84], [43, 13], [8, 46], [86, 76], [55, 53], [36, 88]];

/** Bounded CSS artwork: no requests, tracking, patient data or additional renderer. */
export function HeroAtmosphere({ paused }: { paused: boolean }) {
  const { ref, running } = useArtworkMotion(paused);
  useEffect(() => {
    const element = ref.current;
    if (!element || !running) {
      element?.style.setProperty("--ds-art-shift", "0px");
      return;
    }
    let frame = 0;
    const update = () => {
      frame = 0;
      element.style.setProperty("--ds-art-shift", `${Math.min(24, Math.max(0, window.scrollY * 0.055))}px`);
    };
    const scroll = () => { if (!frame) frame = requestAnimationFrame(update); };
    window.addEventListener("scroll", scroll, { passive: true });
    update();
    return () => {
      window.removeEventListener("scroll", scroll);
      cancelAnimationFrame(frame);
    };
  }, [ref, running]);
  return <div ref={ref} className="ds-hero-atmosphere" data-running={running} aria-hidden="true">
    <span className="ds-fluid ds-fluid--one" />
    <span className="ds-fluid ds-fluid--two" />
    <span className="ds-atmosphere-arc" />
    {points.map(([x, y], index) => <i key={index} className="ds-particle" style={{
      "--ds-point-x": `${x}%`, "--ds-point-y": `${y}%`, "--ds-point-delay": `${-index * 1.7}s`,
    } as CSSProperties} />)}
  </div>;
}
