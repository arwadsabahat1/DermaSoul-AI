import { motion } from "framer-motion";
import { useMotionPreference } from "../../hooks/useMotionPreference";

/** Real heading text stays in the document; only its presentation is animated. */
export function RevealText({ children, delay = 0 }: { children: string; delay?: number }) {
  const reduced = useMotionPreference();
  return (
    <span className="ds-text-mask">
      <motion.span
        className="ds-text-mask-inner"
        initial={reduced ? false : { y: "105%", opacity: 0.45 }}
        animate={{ y: 0, opacity: 1 }}
        transition={{ duration: reduced ? 0 : 0.68, delay: reduced ? 0 : delay, ease: [0.22, 1, 0.36, 1] }}
      >{children}</motion.span>
    </span>
  );
}
