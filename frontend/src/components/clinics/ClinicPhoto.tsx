import { useState } from "react";
import { Building2 } from "lucide-react";
import type { Clinic } from "../../types/clinics";

export function ClinicPhoto({ clinic, index = 0 }: { clinic: Clinic; index?: number }) {
  const [failed, setFailed] = useState(false);
  const photo = clinic.photos[index];
  return <div className={`ds-clinic-photo ds-clinic-photo--${clinic.city === "Islamabad" ? "islamabad" : "rawalpindi"}${photo ? ` ds-clinic-photo--${photo.kind ?? "photo"}` : ""}`}>
    <span className="ds-clinic-photo-art" aria-hidden="true"><Building2 strokeWidth={0.7} /></span>
    {photo && !failed ? <><img src={photo.url} alt={photo.alt} width={640} height={360} loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(true)} /><span className="ds-clinic-image-label">{photo.kind === "logo" ? "Clinic / brand logo" : photo.kind === "portrait" ? "Clinician portrait" : "Clinic photo"}</span></> : <span className="ds-clinic-photo-missing">Clinic photo unavailable</span>}
  </div>;
}
