import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { FileCheck2, ImageIcon, MessageCircle, Pause, Play, Sparkles } from "lucide-react";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import "../../styles/analysis-journey.css";

const steps = [
  { icon: ImageIcon, title: "Add photo", description: "Upload or use your camera" },
  { icon: MessageCircle, title: "Add symptoms", description: "Describe what you notice" },
  { icon: Sparkles, title: "AI assessment", description: "Photo and symptoms together" },
  { icon: FileCheck2, title: "Review results", description: "Understand your next steps" },
];

/** An explanatory illustration. Actual job progress is shown by AnalysisSteps. */
export function AnalysisJourney() {
  const headingId = useId();
  const panel = useRef<HTMLElement>(null);
  const reducedMotion = useMotionPreference();
  const [visible, setVisible] = useState(false);
  const [pageVisible, setPageVisible] = useState(true);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    const updateVisibility = () => setPageVisible(!document.hidden);
    updateVisibility();
    document.addEventListener("visibilitychange", updateVisibility);
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { threshold: 0.1 });
    if (panel.current) observer.observe(panel.current);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", updateVisibility);
    };
  }, []);

  return (
    <section ref={panel} className="ds-analysis-journey" aria-labelledby={headingId}
      data-animated={!reducedMotion} data-running={visible && pageVisible && !paused && !reducedMotion}>
      <div className="ds-analysis-journey-heading">
        <div>
          <p className="ds-analysis-journey-eyebrow">From photo to guidance</p>
          <h2 id={headingId}>Your analysis journey</h2>
        </div>
        {!reducedMotion && <button type="button" className="ds-analysis-journey-pause"
          onClick={() => setPaused(value => !value)}
          aria-label={paused ? "Resume journey animation" : "Pause journey animation"}
          title={paused ? "Resume animation" : "Pause animation"}>
          {paused ? <Play size={14} aria-hidden="true" /> : <Pause size={14} aria-hidden="true" />}
        </button>}
      </div>
      <div className="ds-analysis-journey-flow">
        <div className="ds-analysis-journey-line" aria-hidden="true"><span className="ds-analysis-journey-traveller" /></div>
        <ol aria-label="How an assessment works">
          {steps.map(({ icon: Icon, title, description }, index) => (
            <li key={title} style={{ "--journey-step": index } as CSSProperties}>
              <span className="ds-analysis-journey-icon"><Icon size={24} strokeWidth={1.5} aria-hidden="true" /></span>
              <div className="ds-analysis-journey-copy"><h3>{title}</h3><p>{description}</p></div>
            </li>
          ))}
        </ol>
      </div>
      <p className="ds-analysis-journey-note">AI-assisted educational guidance. A dermatologist can provide a diagnosis.</p>
    </section>
  );
}
