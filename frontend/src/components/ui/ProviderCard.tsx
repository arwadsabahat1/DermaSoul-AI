import { useEffect, useState, type CSSProperties } from "react";
import { ArrowUpRight, BriefcaseBusiness, Languages, Mail, MapPin, Phone, Stethoscope, Video } from "lucide-react";
import type { Dermatologist } from "../../types/models";
import "../../styles/providers.css";

function listValues(value: string | null | undefined) {
  return [...new Set(value?.split(/[,;|\n]/).map(item => item.trim()).filter(Boolean) ?? [])];
}

function webUrl(value: string | null, allowRelative = false) {
  if (!value?.trim()) return null;
  try { const url = new URL(value, allowRelative ? window.location.origin : undefined); return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : null; }
  catch { return null; }
}

export function ProviderCard({ doctor, index = 0 }: { doctor: Dermatologist; index?: number }) {
  const [imageFailed, setImageFailed] = useState(false);
  useEffect(() => setImageFailed(false), [doctor.profile_image_url]);
  const specialties = listValues(doctor.specialties || doctor.specialty_tags);
  const languages = listValues(doctor.languages);
  const location = [doctor.city, doctor.country].filter(Boolean).join(", ");
  const initials = doctor.full_name.trim().split(/\s+/).slice(0, 2).map(part => part[0]?.toUpperCase() ?? "").join("");
  const image = webUrl(doctor.profile_image_url, true);
  const booking = webUrl(doctor.booking_url);
  const primary = booking ? "booking" : doctor.contact_phone ? "phone" : doctor.contact_email ? "email" : null;

  return <article className="ds-provider-card" style={{ "--provider-delay": `${Math.min(index, 5) * 35}ms` } as CSSProperties}>
    <div className="ds-provider-identity">
      <span className="ds-provider-label"><Stethoscope size={13} aria-hidden="true" /> Dermatology provider</span>
      <div className="ds-provider-heading">
        <span className="ds-provider-avatar" aria-hidden="true">
          {initials || <Stethoscope size={26} />}
          {image && !imageFailed ? <img src={image} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setImageFailed(true)} /> : null}
        </span>
        <div><h2>{doctor.full_name}</h2><p>{doctor.clinic_name || "Independent practice"}</p></div>
      </div>
    </div>
    <div className="ds-provider-content">
      <p className="ds-provider-location"><MapPin size={16} aria-hidden="true" /><span>{location || "Location not specified"}</span></p>
      {doctor.years_experience != null || doctor.telemedicine_available ? <div className="ds-provider-facts">
        {doctor.years_experience != null ? <span><BriefcaseBusiness size={13} aria-hidden="true" />{doctor.years_experience} {doctor.years_experience === 1 ? "year" : "years"} experience</span> : null}
        {doctor.telemedicine_available ? <span><Video size={13} aria-hidden="true" /> Telemedicine</span> : null}
      </div> : null}
      {specialties.length ? <div className="ds-provider-specialties"><h3>Specialties</h3><ul>{specialties.map(value => <li key={value}>{value}</li>)}</ul></div> : null}
      {languages.length ? <p className="ds-provider-languages"><Languages size={16} aria-hidden="true" /><span><strong>Languages</strong>{languages.join(", ")}</span></p> : null}
      {doctor.emergency_available ? <p className="ds-provider-emergency">Emergency appointments may be available. Contact the provider to confirm.</p> : null}
    </div>
    <div className="ds-provider-actions">
      {booking ? <a href={booking} target="_blank" rel="noopener noreferrer" className="ds-provider-primary"><span>View booking options</span><ArrowUpRight size={16} aria-hidden="true" /></a> : null}
      {doctor.contact_phone ? <a href={`tel:${doctor.contact_phone}`} className={primary === "phone" ? "ds-provider-primary" : "ds-provider-secondary"}><Phone size={16} aria-hidden="true" /> Call provider</a> : null}
      {doctor.contact_email ? <a href={`mailto:${doctor.contact_email}`} className={primary === "email" ? "ds-provider-primary" : "ds-provider-secondary"}><Mail size={16} aria-hidden="true" /> Email provider</a> : null}
      {!primary ? <p className="ds-provider-no-contact">Contact details are not listed. Ask the directory administrator for current information.</p> : null}
    </div>
  </article>;
}
