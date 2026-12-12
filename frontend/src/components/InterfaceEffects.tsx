import { useEffect } from "react";
import { useLocation } from "react-router-dom";

/** Decorative enhancements only. No form state, navigation or data requests. */
export function InterfaceEffects() {
  const { pathname, search } = useLocation();
  useEffect(() => {
    const preference = matchMedia("(prefers-reduced-motion: reduce)");
    const connection = (
      navigator as Navigator & { connection?: { saveData?: boolean } }
    ).connection;
    let dispose = () => {};
    const synchronize = () => {
      dispose();
      document.documentElement.dataset.dsMotion = preference.matches || connection?.saveData ? "off" : "on";
      if (
        preference.matches ||
        connection?.saveData ||
        !Element.prototype.animate
      )
        return;
      const seen = new WeakSet<Element>();
      const animations = new Set<Animation>();
      let active = true;
      const selector =
        "[data-reveal]:not(.ds-journey), .ds-page-header, .ds-dashboard-header, .ds-dashboard-stats, .ds-card, .ds-empty-state, .ds-timeline > li";
      const observer = new IntersectionObserver(
        (entries) => {
          if (!active || preference.matches) return;
          let index = 0;
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            observer.unobserve(entry.target);
            // Inputs and their focused ancestors remain stationary while someone is typing.
            if (
              entry.target.contains(document.activeElement) ||
              entry.target.querySelector(
                "[role='alert'], [aria-live='assertive']",
              )
            )
              continue;
            (entry.target as HTMLElement).dataset.motionSeen = "true";
            const pop = entry.target.matches(".ds-journey-step, .ds-empty-state");
            const animation = entry.target.animate(
              pop ? [
                { opacity: 0.8, transform: "translateY(10px) scale(0.985)" },
                { opacity: 1, transform: "translateY(-1px) scale(1.003)", offset: 0.76 },
                { opacity: 1, transform: "translateY(0) scale(1)" },
              ] : [
                { opacity: 0.72, transform: "translateY(12px)" },
                { opacity: 1, transform: "translateY(0)" },
              ],
              {
                duration: 440,
                delay: Math.min(index++ * 45, 135),
                easing: "cubic-bezier(.22,1,.36,1)",
              },
            );
            animations.add(animation);
            animation.finished.then(
              () => animations.delete(animation),
              () => animations.delete(animation),
            );
          }
        },
        { threshold: 0.06 },
      );
      const discover = (root: ParentNode) => {
        for (const element of root.querySelectorAll(selector)) {
          if (
            seen.has(element) ||
            element.closest("[role='alert'], [aria-live='assertive']")
          )
            continue;
          seen.add(element);
          observer.observe(element);
        }
      };
      discover(document);
      // Only inspect added subtrees; a refresh never rescans the entire document.
      const mutations = new MutationObserver((records) => {
        if (!active) return;
        for (const record of records)
          for (const node of record.addedNodes) {
            if (!(node instanceof HTMLElement)) continue;
            if (node.matches(selector) && !seen.has(node)) {
              seen.add(node);
              observer.observe(node);
            }
            if (node.children.length) discover(node);
          }
      });
      const focus = (event: FocusEvent) => {
        if (!(event.target instanceof Node)) return;
        for (const animation of animations) {
          const target = (animation.effect as KeyframeEffect | null)?.target;
          if (target?.contains(event.target)) animation.cancel();
        }
      };
      const visibility = () => {
        document.documentElement.dataset.dsPageHidden = String(document.hidden);
        for (const animation of animations) {
          if (document.hidden) animation.pause();
          else animation.play();
        }
      };
      document.addEventListener("focusin", focus);
      document.addEventListener("visibilitychange", visibility);
      visibility();
      mutations.observe(
        document.getElementById("main-content") ?? document.body,
        { childList: true, subtree: true },
      );
      dispose = () => {
        active = false;
        observer.disconnect();
        mutations.disconnect();
        document.removeEventListener("focusin", focus);
        document.removeEventListener("visibilitychange", visibility);
        animations.forEach((animation) => animation.cancel());
        animations.clear();
      };
    };
    synchronize();
    preference.addEventListener("change", synchronize);
    return () => {
      dispose();
      preference.removeEventListener("change", synchronize);
    };
  }, [pathname, search]);
  return null;
}
