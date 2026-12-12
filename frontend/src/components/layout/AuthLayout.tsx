import type { ReactNode } from "react";
import { motion } from "framer-motion";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import { Camera, LockKeyhole, MessageCircle, Sparkles } from "lucide-react";
import { CareArtwork } from "../ui/CareArtwork";
import { RevealText } from "../ui/RevealText";

/** Presentation only; the calling page owns all account state and actions. */
export function AuthLayout({
  title,
  eyebrow,
  description,
  children,
}: {
  title: string;
  eyebrow: string;
  description?: string;
  children: ReactNode;
}) {
  const reduced = useMotionPreference();
  return (
    <div className="ds-auth">
      <aside className="ds-auth-story" aria-label="Your DermaSoul journey">
        <p className="ds-eyebrow">A little clarity, every day.</p>
        <h2 className="ds-display">
          Your skin.
          <br />
          Your story.
          <br />
          <em>Your next step.</em>
        </h2>
        <p>
          A place to understand what you’re noticing and keep your care
          connected.
        </p>
        <div className="ds-auth-art" aria-hidden="true">
          <CareArtwork />
          <span>
            <Sparkles size={20} />
            Made around you
          </span>
        </div>
        <ul>
          <li>
            <Camera aria-hidden="true" />
            <span>Photo and symptom assessments</span>
          </li>
          <li>
            <MessageCircle aria-hidden="true" />
            <span>Conversations with your dermatologist</span>
          </li>
          <li>
            <LockKeyhole aria-hidden="true" />
            <span>Sharing that you control</span>
          </li>
        </ul>
      </aside>
      <motion.div
        className="ds-auth-panel"
        initial={reduced ? false : { y: 12 }}
        animate={{ y: 0 }}
      >
        <p className="ds-eyebrow">{eyebrow}</p>
        <h1 className="ds-display"><RevealText>{title}</RevealText></h1>
        {description && <p className="ds-auth-description">{description}</p>}
        <div className="ds-auth-content">{children}</div>
      </motion.div>
    </div>
  );
}
