import { motion } from "framer-motion";
import { useMotionPreference } from "../../hooks/useMotionPreference";

export function PageLoader() {
  const reduced = useMotionPreference();
  return (
    <div role="status" className="flex min-h-screen items-center justify-center bg-cream-100">
      <div className="flex flex-col items-center gap-4">
        <motion.div
          className="relative h-16 w-16"
          aria-hidden="true"
          animate={{ rotate: reduced ? 0 : 360 }}
          transition={reduced ? { duration: 0 } : { repeat: Infinity, duration: 1.1, ease: "linear" }}
        >
          <div className="absolute inset-0 rounded-full border-2 border-sage-400/30" />
          <div className="absolute inset-0 rounded-full border-2 border-t-forest-900 border-transparent" />
        </motion.div>
        <p
          className="text-sm tracking-wide text-forest-900/80"
          style={{ fontFamily: "var(--font-display)", fontStyle: "italic" }}
        >
          Preparing your space…
        </p>
      </div>
    </div>
  );
}
