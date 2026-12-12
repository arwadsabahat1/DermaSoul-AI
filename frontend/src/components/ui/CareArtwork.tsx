import { useArtworkMotion } from "../../hooks/useArtworkMotion";

/** A shared, lightweight brand illustration. Decorative; never represents patient data. */
export function CareArtwork({ className = "" }: { className?: string }) {
  const { ref, running } = useArtworkMotion();
  return (
    <div ref={ref} className={`ds-care-art ${className}`} data-running={running} aria-hidden="true">
      <span className="ds-care-orbit ds-care-orbit--outer" />
      <span className="ds-care-orbit ds-care-orbit--inner" />
      <span className="ds-care-core" />
      <span className="ds-care-satellite" />
      <span className="ds-care-spark" />
    </div>
  );
}
