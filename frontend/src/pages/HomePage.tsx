import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import { useMotionPreference } from "../hooks/useMotionPreference";
import {
  BookOpen,
  Camera,
  Check,
  Heart,
  Layers3,
  LockKeyhole,
  MessageCircle,
  Pause,
  Play,
  ShieldCheck,
  Sparkles,
  Stethoscope,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { fetchArticles } from "../api/education";
import { CANONICAL_CONDITIONS } from "../constants/conditionsCatalog";
import type { EducationArticleSummary } from "../types/models";
import { HeroSculpture } from "../components/HeroSculpture";
import { HeroAtmosphere } from "../components/HeroAtmosphere";
import { RevealText } from "../components/ui/RevealText";
export function HomePage() {
  const { user } = useAuth();
  const reduced = useMotionPreference();
  const [paused, setPaused] = useState(false);
  const [articles, setArticles] = useState<EducationArticleSummary[]>([]);
  useEffect(() => {
    let active = true;
    fetchArticles({ limit: 120, offset: 0 })
      .then((items) => {
        if (active) setArticles(items);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  const guides = useMemo(
    () =>
      articles.length
        ? articles.slice(0, 8).map((a) => ({ title: a.title, slug: a.slug }))
        : CANONICAL_CONDITIONS.slice(0, 8),
    [articles],
  );
  const start = user ? "/app/analyze" : "/register";
  return (
    <div className="ds-home" data-art-paused={paused}>
      <section className="ds-home-hero">
        <motion.div
          className="ds-home-copy"
          initial={reduced ? false : { y: 18 }}
          animate={{ y: 0 }}
          transition={{ duration: 0.6 }}
        >
          <div className="ds-eyebrow">Skin insights, with human care</div>
          <h1 className="ds-display">
            <RevealText>Understand</RevealText>
            <br />
            <RevealText delay={0.08}>your skin.</RevealText><em><RevealText delay={0.16}>Own your next step.</RevealText></em>
          </h1>
          <p>
            Start with a photo. Get AI-assisted insights. Bring a dermatologist
            into the conversation.
          </p>
          <div className="ds-home-actions">
            <Link className="ds-button" to={start}>
              <Sparkles aria-hidden />
              Start an assessment
            </Link>
            <a className="ds-link" href="#how-it-works">
              See how it works
            </a>
          </div>
          <div className="ds-home-assurance">
            <span>
              <LockKeyhole aria-hidden />
              You control sharing
            </span>
            <span>
              <Heart aria-hidden />
              Care, at your pace
            </span>
          </div>
        </motion.div>
        <div className="ds-hero-art">
          <HeroAtmosphere paused={paused} />
          <div className="ds-art-grid" aria-hidden="true" />
          <span className="ds-art-caption" aria-hidden="true">A little science. A lot of care.</span>
          <div className="ds-orbit" aria-hidden />
          <div className="ds-orbit ds-orbit--second" aria-hidden />
          <HeroSculpture paused={paused} />
          <div className="ds-hero-chip ds-hero-chip--one ds-glass">
            <span>
              <Camera aria-hidden />
            </span>
            <div>
              <strong>A clearer starting point</strong>
              <small>Photo + symptom context</small>
            </div>
          </div>
          <div className="ds-hero-chip ds-hero-chip--two ds-glass">
            <span>
              <Stethoscope aria-hidden />
            </span>
            <div>
              <strong>A human perspective</strong>
              <small>Share with a dermatologist</small>
            </div>
          </div>
          <div className="ds-hero-chip ds-hero-chip--three ds-glass">
            <span>
              <Check aria-hidden />
            </span>
            <div>
              <strong>Every step, together</strong>
              <small>Your personal case timeline</small>
            </div>
          </div>
          {!reduced ? (
            <button
              type="button"
              className="ds-motion-toggle"
              aria-pressed={paused}
              onClick={() => setPaused((v) => !v)}
            >
              {paused ? <Play aria-hidden /> : <Pause aria-hidden />}
              {paused ? "Play artwork" : "Pause artwork"}
            </button>
          ) : null}
        </div>
      </section>
      <section
        id="how-it-works"
        data-reveal
        aria-labelledby="journey-title"
        className="ds-journey"
      >
        <div className="ds-journey-intro">
          <p className="ds-eyebrow">From question to next step</p>
          <h2 id="journey-title" className="ds-display">
            Clarity starts
            <br />
            with you.
          </h2>
        </div>
        {[
          {
            Icon: Camera,
            title: "Start with a photo",
            body: "Upload a clear image and tell us what you have noticed.",
            detailLabel: "Photo checklist",
            note: "Use a clear, close photo of the affected area. Images are checked before a condition assessment.",
          },
          {
            Icon: Layers3,
            title: "Understand the assessment",
            body: "Explore model suggestions, important limitations and helpful context.",
            detailLabel: "Understanding results",
            note: "AI suggestions can be wrong. A confidence score describes the model output, not a confirmed diagnosis.",
          },
          {
            Icon: Stethoscope,
            title: "Bring in a dermatologist",
            body: "Share your saved assessment and keep the conversation in one place.",
            detailLabel: "Sharing & privacy",
            note: "Sharing is optional. You choose an approved dermatologist and can manage access from your saved case.",
          },
        ].map(({ Icon, title, body, detailLabel, note }, index) => (
          <div key={title} className="ds-journey-step" data-reveal>
            <span className="ds-step-number" aria-hidden="true">0{index + 1}</span>
            <Icon aria-hidden />
            <h3>{title}</h3>
            <p>{body}</p>
            <details className="ds-journey-details">
              <summary>
                <span className="ds-detail-label">{detailLabel}</span>
                <span className="ds-detail-toggle" aria-hidden="true">+</span>
              </summary>
              <p>{note}</p>
            </details>
          </div>
        ))}
      </section>
      <section className="ds-section" aria-labelledby="care-title">
        <div className="ds-section-heading" data-reveal>
          <div>
            <p className="ds-eyebrow">Made around your next step</p>
            <h2 id="care-title" className="ds-display">
              A little clarity.
              <br />
              <em>A more connected journey.</em>
            </h2>
          </div>
          <p>
            From your first question to a doctor’s feedback, keep the details
            that matter together.
          </p>
        </div>
        <div className="ds-home-features">
          <article className="ds-feature-main" data-reveal>
            <div>
              <p className="ds-eyebrow">Your case, connected</p>
              <h3 className="ds-display">
                The conversation
                <br />
                continues here.
              </h3>
              <p>
                Share an assessment, answer your doctor’s questions, and return
                to a dated timeline of your case.
              </p>
            </div>
            <div className="ds-mini-timeline">
              <MessageCircle aria-hidden />
              <div>
                <b>Questions, answers and feedback</b>
                <span>Recorded together in your shared case</span>
              </div>
            </div>
          </article>
          <div className="ds-feature-stack">
            <article data-reveal>
              <ShieldCheck aria-hidden />
              <h3>You choose what to share.</h3>
              <p>
                Choose an approved dermatologist for your assessment and manage
                access from your case.
              </p>
            </article>
            <article data-reveal>
              <BookOpen aria-hidden />
              <h3>Understanding comes first.</h3>
              <p>
                Explore plain-language skin education alongside model
                limitations and guidance on seeking professional care.
              </p>
            </article>
          </div>
        </div>
      </section>
      <section className="ds-section" aria-labelledby="library-title">
        <div className="ds-section-heading" data-reveal>
          <div>
            <p className="ds-eyebrow">A little knowledge goes a long way</p>
            <h2 id="library-title" className="ds-display">
              Get to know your skin.
            </h2>
          </div>
          <Link to="/conditions" className="ds-link">
            Explore the skin library
          </Link>
        </div>
        <div className="ds-education-links">
          {guides.map((guide) => (
            <Link
              key={guide.slug}
              to={`/conditions/${encodeURIComponent(guide.slug)}`}
            >
              <BookOpen aria-hidden />
              {guide.title}
            </Link>
          ))}
        </div>
      </section>
      <section className="ds-home-closing" data-reveal>
        <h2 className="ds-display">
          Your next step
          <br />
          <em>starts with you.</em>
        </h2>
        <p>
          A photo, a little context, and a place to make sense of it. Begin when
          you’re ready.
        </p>
        <Link to={start} className="ds-button">
          Start an assessment
        </Link>
        <small className="ds-disclaimer">
          DermaSoul offers educational support. AI suggestions can be incorrect
          and do not replace a medical diagnosis or professional care.
        </small>
      </section>
    </div>
  );
}
