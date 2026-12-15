import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowRight, ArrowUp, ArrowUpRight, Mail, ShieldCheck } from "lucide-react";
import { useAuth } from "../../contexts/AuthContext";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import { SUPPORT_EMAIL } from "../../constants/site";
import { Brand } from "../ui/Brand";
import { ContactEmail } from "../ui/ContactEmail";
import "../../styles/footer.css";
export function SiteFooter() {
  const { user } = useAuth();
  const reduced = useMotionPreference();
  const { pathname } = useLocation();
  const footer = useRef<HTMLElement>(null);
  const [revealed, setRevealed] = useState(false);
  const [curtain, setCurtain] = useState(false);
  useEffect(() => {
    const element = footer.current;
    const content = document.getElementById("main-content");
    if (!element || !content) return;
    let frame = 0;
    let played = false;
    setRevealed(false);
    const measure = () => {
      frame = 0;
      const height = element.offsetHeight;
      // Let tall footers reveal below the header, then scroll to their last row.
      // Larger text must not silently disable the curtain on shorter desktops.
      const header = content.parentElement?.querySelector(":scope > .ds-header");
      const topGap = (header?.getBoundingClientRect().height ?? 94) + 12;
      element.style.setProperty("--ds-footer-bottom", `${Math.min(0, window.innerHeight - height - topGap)}px`);
      const canCurtain = !reduced && window.innerWidth > 650;
      setCurtain(canCurtain);
      const bounds = element.getBoundingClientRect();
      const exposed = canCurtain ? window.innerHeight - Math.max(content.getBoundingClientRect().bottom, bounds.top) : window.innerHeight - bounds.top;
      // Start the slower entrance as the curtain first exposes the footer.
      if (!played && exposed > Math.min(height * .18, window.innerHeight * .16)) {
        played = true;
        setRevealed(true);
      }
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(measure); };
    const onScroll = () => { if (!played) schedule(); };
    const observer = new ResizeObserver(schedule);
    observer.observe(element);
    observer.observe(content);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", schedule);
    measure();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", schedule);
    };
  }, [pathname, reduced]);
  const analysisLink = user ? "/app/analyze" : "/login";
  const analysisState = user ? undefined : { from: "/app/analyze" };
  function backToTop() {
    document.getElementById("main-content")?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: reduced ? "instant" : "smooth" });
  }
  return (
    <footer ref={footer} className="ds-footer ds-footer--enhanced" data-revealed={revealed} data-curtain={curtain}>
      <div className="ds-footer-atmosphere" aria-hidden="true"><div className="ds-footer-wash" /><svg className="ds-footer-contours" viewBox="0 0 750 650" fill="none"><path d="M710 70C490-75 120 15 95 240S375 625 620 490 915 195 710 70Z" /><path d="M750 20C470-145 50-20 35 240S370 710 670 545 980 140 750 20Z" /><path d="M780-35C480-205-15-75-20 245s375 535 745 350 355-540 55-630Z" /></svg></div>
      <div className="ds-footer-wrap">
        <div className="ds-footer-invitation">
          <div><span className="ds-footer-eyebrow">A little clarity, every day</span><h2><span className="ds-footer-mask"><span>Your next step,</span></span>{" "}<span className="ds-footer-mask"><span><em>a little clearer.</em></span></span></h2></div>
          <Link to={analysisLink} state={analysisState} className="ds-footer-cta">Start an assessment<ArrowUpRight size={19} aria-hidden="true" /></Link>
        </div>
        <div className="ds-footer-content">
        <div className="ds-footer-brand-block">
          <Brand />
          <p>Understand your skin. Explore useful guidance. Find your next conversation with a professional.</p>
          <div className="ds-footer-contact"><span><Mail size={14} aria-hidden="true" /> Questions? We’re here.</span><ContactEmail /></div>
        </div>
        <nav aria-label="Footer navigation" className="ds-footer-groups">
          <div><h3>Explore</h3>
            <Link to={analysisLink} state={analysisState}>Skin analysis<ArrowRight aria-hidden="true" /></Link>
            <Link to="/conditions">Skin library<ArrowRight aria-hidden="true" /></Link>
            <Link to="/clinics">Find a clinic<ArrowRight aria-hidden="true" /></Link>
            <Link to="/about">About DermaSoul<ArrowRight aria-hidden="true" /></Link>
          </div>
          <div><h3>Your account</h3>
            {user ? <><Link to="/app/dashboard">Dashboard<ArrowRight aria-hidden="true" /></Link><Link to="/app/profile">My profile<ArrowRight aria-hidden="true" /></Link><Link to="/app/consultations">Assessment history<ArrowRight aria-hidden="true" /></Link></> : <><Link to="/login">Sign in<ArrowRight aria-hidden="true" /></Link><Link to="/register">Create an account<ArrowRight aria-hidden="true" /></Link></>}
          </div>
          <div><h3>Information</h3>
            <Link to="/privacy">Privacy policy<ArrowRight aria-hidden="true" /></Link>
            <Link to="/terms">Terms & conditions<ArrowRight aria-hidden="true" /></Link>
            <Link to="/privacy#cookies">Cookies explained<ArrowRight aria-hidden="true" /></Link>
            <a href={`mailto:${SUPPORT_EMAIL}?subject=DermaSoul%20clinic%20listing%20correction`}>Report a listing issue<ArrowUpRight aria-hidden="true" /></a>
          </div>
        </nav>
        </div>
        <div className="ds-footer-base">
          <p className="ds-footer-disclaimer"><ShieldCheck size={16} aria-hidden="true" /><span>Educational AI guidance. Not a medical diagnosis.</span></p>
          <div className="ds-footer-bottom-right"><span>© {new Date().getFullYear()} DermaSoul.</span><button type="button" onClick={backToTop} className="ds-footer-top" aria-label="Back to top" title="Back to top"><ArrowUp size={18} aria-hidden="true" /></button></div>
        </div>
      </div>
    </footer>
  );
}

export function WorkspaceFooter() {
  return <footer className="ds-workspace-footer" aria-label="Workspace legal information">
    <p>Educational AI guidance. Not a medical diagnosis.</p>
    <nav aria-label="Workspace information"><Link to="/privacy">Privacy policy</Link><Link to="/terms">Terms & conditions</Link><a href={`mailto:${SUPPORT_EMAIL}`}>Contact</a></nav>
  </footer>;
}
