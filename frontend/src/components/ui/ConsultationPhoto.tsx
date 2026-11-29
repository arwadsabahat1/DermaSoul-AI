import { useEffect, useRef, useState } from "react";
import { ImageIcon } from "lucide-react";
import { fetchConsultationImageBlob } from "../../api/consultations";

/** Fetch protected thumbnails only as their card approaches the viewport. */
export function ConsultationPhoto({
  consultationId,
  thumbnail = true,
}: {
  consultationId: string;
  thumbnail?: boolean;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    let blobUrl: string | null = null;

    const controller = new AbortController();
    let started = false;
    const load = () => {
      if (started || cancelled) return;
      started = true;
      void fetchConsultationImageBlob(
        consultationId,
        thumbnail,
        controller.signal,
      ).then((url) => {
        if (!url) {
          if (!cancelled) setSrc(null);
          return;
        }
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        blobUrl = url;
        setSrc(url);
      });
    };
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          load();
          observer.disconnect();
        }
      },
      { rootMargin: "160px" },
    );
    if (host.current) observer.observe(host.current);

    return () => {
      cancelled = true;
      controller.abort();
      observer.disconnect();
      if (blobUrl) URL.revokeObjectURL(blobUrl);
      setSrc(null);
    };
  }, [consultationId, thumbnail]);

  return (
    <div ref={host} className="h-full w-full">
      {src ? (
        <img
          src={src}
          alt="Consultation"
          className="h-full w-full rounded-2xl object-cover transition-transform duration-500 group-hover:scale-[1.02]"
        />
      ) : (
        <div className="flex h-full w-full items-center justify-center rounded-2xl bg-forest-900/5 text-forest-900/80">
          <ImageIcon aria-hidden className="h-8 w-8" />
        </div>
      )}
    </div>
  );
}
