import { motion } from "framer-motion";
import { useMotionPreference } from "../../hooks/useMotionPreference";
import type { ReactNode } from "react";
export function GlassCard({
  children,
  className = "",
  hover = false,
}: {
  children: ReactNode;
  className?: string;
  hover?: boolean;
}) {
  const reduced = useMotionPreference();
  return (
    <motion.div
      initial={false}
      whileHover={
        hover && !reduced ? { y: -4, transition: { duration: 0.2 } } : undefined
      }
      className={`ds-card ${hover ? "transition-shadow hover:shadow-soft" : ""} ${className}`}
    >
      {children}
    </motion.div>
  );
}
