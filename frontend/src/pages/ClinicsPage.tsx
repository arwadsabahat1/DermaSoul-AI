import { useEffect, useState, type ReactNode, type CSSProperties } from "react";
import { useSearchParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, ArrowUpRight, Building2, Check, ChevronLeft, ChevronRight, Clock3, GitCompareArrows, Globe, LoaderCircle, Mail, MapPin, Navigation, Phone, Search, ShieldCheck, SlidersHorizontal, Star, X } from "lucide-react";
import { clinics } from "../data/clinics";
import type { Clinic } from "../types/clinics";
import { clinicDirectionsUrl, clinicEmail, clinicExternalUrl, clinicMapEmbed, clinicMapUrl, clinicReviewCount, clinicReviewPreview, clinicTelephone, filterClinics } from "../lib/clinics";
import { ClinicDialog } from "../components/clinics/ClinicDialog";
import { ClinicPhoto } from "../components/clinics/ClinicPhoto";
import "../styles/clinics.css";

const PAGE_SIZE = 9;
type Modal = { kind: "clinic"; id: string; map: boolean; fromComparison?: boolean } | { kind: "compare" } | null;

function ExternalLink({ href, children, className = "ds-link" }: { href: string | null; children: ReactNode; className?: string }) {
  const safe = clinicExternalUrl(href);
  return safe ? <a href={safe} target="_blank" rel="noopener noreferrer" className={className}>{children}<ArrowUpRight aria-hidden="true" size={15} /></a> : null;
}

function Stars({ value }: { value: number }) {
  return <span className="ds-clinic-stars" aria-hidden="true">{Array.from({ length: 5 }, (_, index) => <span className="ds-clinic-star" key={index}><Star size={15} /><span style={{ width: `${Math.max(0, Math.min(1, value - index)) * 100}%` }}><Star size={15} /></span></span>)}</span>;
}

function Rating({ clinic, detailed = false }: { clinic: Clinic; detailed?: boolean }) {
  return <div className="ds-clinic-rating">
    {clinic.rating?.value != null ? <><strong>{clinic.rating.value.toFixed(1)}<span className="sr-only"> out of 5</span></strong><Stars value={clinic.rating.value} /><span>{clinic.rating.count != null || clinic.rating.countLabel ? <>({clinicReviewCount(clinic)})<span className="sr-only"> reviews</span></> : "Review count unavailable"}</span></> : <span>{clinic.rating?.count != null ? `${clinicReviewCount(clinic)} reported reviews · score unavailable` : "Rating not sourced"}</span>}
    {detailed && clinic.rating ? <p className="ds-clinic-rating-source"><ExternalLink href={clinic.rating.source}>{clinic.rating.provider}</ExternalLink><span>Checked {clinic.checkedAt}{clinic.rating.recordedAt ? `; source recorded ${clinic.rating.recordedAt}` : ""}. Reported figures, not live Google data.</span>{clinic.rating.notes ? <span>{clinic.rating.notes}</span> : null}{clinic.rating.countSource ? <ExternalLink href={clinic.rating.countSource}>Review count source</ExternalLink> : null}</p> : null}
  </div>;
}

function ClinicContact({ clinic }: { clinic: Clinic }) {
  const phone = clinicTelephone(clinic.phone);
  const email = clinicEmail(clinic.email);
  return <div className="ds-clinic-contact-grid">
    <section><h3><Phone aria-hidden="true" size={16} /> {clinic.phoneKind === "booking-platform" ? "Booking helpline" : "Phone"}</h3>{phone ? <a className="ds-link" href={phone}>{clinic.phone}</a> : <p>Direct phone not established</p>}{clinic.phoneKind === "booking-platform" ? <p>This is a booking platform, not the clinic’s direct number.</p> : null}</section>
    <section><h3><Mail aria-hidden="true" size={16} /> Email</h3>{email ? <a className="ds-link" href={email}>{clinic.email}</a> : <p>Email not published or verified</p>}</section>
    <section><h3><Globe aria-hidden="true" size={16} /> Website</h3>{clinic.website ? <ExternalLink href={clinic.website}>Visit clinic website</ExternalLink> : <p>Official website not established</p>}</section>
    <section><h3><Clock3 aria-hidden="true" size={16} /> Listed opening times</h3><p>{clinic.hours.days ?? "Days need confirmation"}</p><p>{clinic.hours.opens && clinic.hours.closes ? `${clinic.hours.opens} – ${clinic.hours.closes}` : "Hours need confirmation"}</p><p className="ds-clinic-fine">{clinic.hours.note}</p></section>
  </div>;
}

function ClinicMap({ clinic }: { clinic: Clinic }) {
  const [mapState, setMapState] = useState<"loading" | "loaded" | "slow" | "error">("loading");
  const [attempt, setAttempt] = useState(0);
  const [origin, setOrigin] = useState("");
  const [mode, setMode] = useState("driving");
  useEffect(() => {
    const timeout = window.setTimeout(() => setMapState(current => current === "loading" ? "slow" : current), 12_000);
    return () => window.clearTimeout(timeout);
  }, [attempt]);
  return <section className="ds-clinic-map-section" aria-label="Clinic map and directions">
    <div className="ds-clinic-address"><MapPin aria-hidden="true" /><p>{clinic.address}</p></div>
    <div className="ds-clinic-map-frame" aria-busy={mapState === "loading"}>
      <iframe key={attempt} title={`Google Maps location for ${clinic.name}`} src={clinicMapEmbed(clinic)} width="800" height="380" loading="eager" referrerPolicy="no-referrer" sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox" onLoad={() => setMapState("loaded")} onError={() => setMapState("error")} />
      {mapState === "loading" ? <div className="ds-clinic-map-loading" role="status"><span><LoaderCircle size={20} aria-hidden="true" /> Opening Google Maps…</span></div> : null}
    </div>
    {mapState === "slow" || mapState === "error" ? <div className="ds-clinic-map-notice" role="status"><p>{mapState === "slow" ? "The map is taking longer than usual." : "The embedded map couldn’t load."} You can still open the location or directions in Google Maps below.</p><button className="ds-clinic-clear" type="button" onClick={() => { setMapState("loading"); setAttempt(current => current + 1); }}>Retry map</button></div> : null}
    <div className="ds-clinic-route-fields">
      <label>Starting point<input value={origin} onChange={event => setOrigin(event.target.value)} maxLength={200} placeholder="Area, landmark or full address" autoComplete="off" /></label>
      <label>Travel mode<select value={mode} onChange={event => setMode(event.target.value)}><option value="driving">Driving</option><option value="walking">Walking</option><option value="transit">Public transport</option></select></label>
      <ExternalLink href={clinicDirectionsUrl(clinic, origin, mode)} className="ds-button"><Navigation size={16} aria-hidden="true" /> Get directions</ExternalLink>
    </div>
    <p className="ds-clinic-fine">This view connects to Google automatically. Confirm the branch and entrance before travelling. Directions open in Google Maps in a new tab or its mobile app. Leave the starting point blank to choose it there. Map availability depends on Google.</p>
    <ExternalLink href={clinicMapUrl(clinic)}>Open location in Google Maps</ExternalLink>
  </section>;
}

function ClinicDetails({ clinic, map, onMap }: { clinic: Clinic; map: boolean; onMap: (show: boolean) => void }) {
  const reviews = clinicReviewPreview(clinic);
  return <div className="ds-clinic-detail">
    {map ? <><button className="ds-clinic-back" type="button" onClick={() => onMap(false)}><ArrowLeft size={16} aria-hidden="true" /> Back to clinic details</button><ClinicMap clinic={clinic} /></> : <>
      <div className="ds-clinic-detail-summary"><span className="ds-clinic-chip">{clinic.city}</span><span className="ds-clinic-chip">{clinic.category}</span></div>
      <div className="ds-clinic-gallery">{clinic.photos.length ? clinic.photos.map((photo, index) => <figure key={photo.url}><ClinicPhoto clinic={clinic} index={index} /><figcaption><ExternalLink href={photo.source}>{photo.credit}</ExternalLink></figcaption></figure>) : <ClinicPhoto clinic={clinic} />}</div>
      <p className="ds-clinic-photo-link"><ExternalLink href={clinicMapUrl(clinic)}>See clinic photos on Google Maps</ExternalLink><span>Opens the clinic listing; choose Photos there.</span></p>
      <p className="ds-clinic-description">{clinic.description}</p>
      <p className="ds-clinic-fine">Listed services: {clinic.services}. Contact the clinic to confirm suitability and availability.</p>
      <button type="button" className="ds-clinic-location-button" onClick={() => onMap(true)}><span className="ds-clinic-map-symbol" aria-hidden="true"><MapPin /></span><span><strong>Location & directions</strong><span>{clinic.address}</span></span><ArrowUpRight aria-hidden="true" /></button>
      <ClinicContact clinic={clinic} />
      <section className="ds-clinic-reviews" aria-label="Clinic review preview"><div className="ds-clinic-review-heading"><h3>Reviews & ratings</h3>{reviews.length ? <span>{reviews.length} {reviews.length === 1 ? "review" : "reviews"} shown</span> : null}</div>{reviews.length ? <ol className="ds-clinic-review-list">{reviews.map((review, index) => <li className="ds-clinic-review" key={`${review.source}-${index}`}><div className="ds-clinic-review-person"><span className="ds-clinic-review-avatar" aria-hidden="true">{review.author.trim().slice(0, 1).toLocaleUpperCase()}</span><div><strong dir="auto">{review.author}</strong>{review.date ? <span>{review.date}</span> : null}</div>{review.rating != null ? <span className="ds-clinic-review-score"><span className="sr-only">Reviewer rating: </span>{review.rating.toFixed(1)}<span className="sr-only"> out of 5</span><Stars value={review.rating} /></span> : null}</div>{review.kind === "summary" ? <p>{review.excerpt}</p> : <blockquote><p>“{review.excerpt}”</p></blockquote>}<ExternalLink href={review.source}>{review.label}</ExternalLink></li>)}</ol> : <p>We haven’t sourced review text for this branch yet. Open its Google Maps listing to read available reviews.</p>}<ExternalLink href={clinicMapUrl(clinic)} className="ds-button ds-clinic-more-reviews">Read more reviews on Google Maps</ExternalLink><p className="ds-clinic-fine">Up to five sourced reviews are previewed here. Summaries are labelled and linked to their source. The overall rating comes from the labelled listing, not these five reviews. Website-selected reviews may not represent all feedback; they do not verify clinical quality.</p></section>
      <details className="ds-clinic-sources"><summary>Sources & information to confirm</summary><Rating clinic={clinic} detailed /><p>Directory research checked {clinic.checkedAt}. Online sources can become outdated. {clinic.notes}</p><ul>{clinic.sources.map(source => <li key={source}><ExternalLink href={source}>{new URL(source).hostname}</ExternalLink></li>)}</ul></details>
    </>}
  </div>;
}

function Comparison({ rows, onOpen, onChangeSelection }: { rows: Clinic[]; onOpen: (id: string, map: boolean) => void; onChangeSelection: () => void }) {
  const [section, setSection] = useState("all");
  const [differencesOnly, setDifferencesOnly] = useState(false);
  const fields: { label: string; group: string; value: (clinic: Clinic) => string; render: (clinic: Clinic) => ReactNode }[] = [
    { label: "City & address", group: "contact", value: c => `${c.city} ${c.address}`, render: c => <><span className="ds-clinic-compare-city"><MapPin size={14} aria-hidden="true" />{c.city}</span><p>{c.address}</p></> },
    { label: "Clinic focus", group: "services", value: c => c.category, render: c => <span className="ds-clinic-chip">{c.category}</span> },
    { label: "Listed services", group: "services", value: c => c.services, render: c => c.services },
    { label: "Reported rating", group: "all", value: c => JSON.stringify(c.rating), render: c => <><Rating clinic={c} /><details className="ds-clinic-compare-source"><summary>Rating source</summary><Rating clinic={c} detailed /></details></> },
    { label: "Listed opening times", group: "contact", value: c => JSON.stringify(c.hours), render: c => <><strong>{c.hours.days ?? "Confirm days"}</strong><p>{c.hours.opens && c.hours.closes ? `${c.hours.opens} – ${c.hours.closes}` : "Confirm hours"}</p>{c.hours.note ? <p>{c.hours.note}</p> : null}</> },
    { label: "Phone", group: "contact", value: c => `${c.phone ?? ""} ${c.phoneKind}`, render: c => <>{clinicTelephone(c.phone) ? <a className="ds-link" href={clinicTelephone(c.phone)}>{c.phone}</a> : "Not established"}<p>{c.phoneKind === "booking-platform" ? "Booking platform helpline" : "Public business contact"}</p></> },
    { label: "Email", group: "contact", value: c => c.email ?? "", render: c => clinicEmail(c.email) ? <a className="ds-link" href={clinicEmail(c.email)}>{c.email}</a> : "Not established" },
    { label: "Website", group: "contact", value: c => c.website ?? "", render: c => c.website ? <ExternalLink href={c.website}>Visit website</ExternalLink> : "Not established" },
  ];
  const different = (field: typeof fields[number]) => new Set(rows.map(c => field.value(c).trim().toLocaleLowerCase())).size > 1;
  const visibleFields = fields.filter(field => (section === "all" || field.group === section) && (!differencesOnly || different(field)));
  return <div className="ds-clinic-comparison">
    <div className="ds-clinic-compare-intro"><span className="ds-clinic-compare-emblem" aria-hidden="true"><GitCompareArrows size={27} /></span><div><p className="ds-eyebrow">A little perspective</p><h3>Find the fit for <em>you.</em></h3><p>{rows.length} clinics, one clear view. Explore the details that matter to your visit.</p></div><button type="button" className="ds-clinic-compare-change" onClick={onChangeSelection}>Change clinics <ArrowLeft size={15} aria-hidden="true" /></button></div>
    <div className="ds-clinic-compare-controls"><div role="group" aria-label="Comparison sections" className="ds-clinic-compare-sections">{[{ id: "all", label: "All details" }, { id: "services", label: "Services" }, { id: "contact", label: "Contact & hours" }].map(item => <button key={item.id} type="button" aria-pressed={section === item.id} onClick={() => setSection(item.id)}>{item.label}</button>)}</div><label className="ds-clinic-differences-toggle"><input type="checkbox" checked={differencesOnly} onChange={event => setDifferencesOnly(event.target.checked)} />Show differences only</label></div>
    <div className="ds-clinic-compare-caption"><p role="status">{visibleFields.length} {visibleFields.length === 1 ? "detail" : "details"} shown · Differences highlighted</p><span><ChevronLeft size={13} aria-hidden="true" /> Swipe to compare <ChevronRight size={13} aria-hidden="true" /></span></div>
    <div className="ds-clinic-table-scroll" role="region" aria-label="Clinic comparison table" tabIndex={0}><table><caption className="sr-only">Published clinic information, grouped by feature. Ratings do not establish clinical quality.</caption><thead><tr><th scope="col"><span className="ds-eyebrow">Your shortlist</span><span className="ds-clinic-compare-count">{rows.length}<small>clinics</small></span></th>{rows.map((c, index) => <th scope="col" key={c.id}><div className="ds-clinic-compare-option" style={{ "--clinic-delay": `${index * 60}ms` } as CSSProperties}><div className="ds-clinic-compare-image"><ClinicPhoto clinic={c} /><span className="ds-clinic-option-number">Option {String(index + 1).padStart(2, "0")}</span></div><div className="ds-clinic-compare-option-body"><h3>{c.name}</h3><Rating clinic={c} /><div className="ds-clinic-compare-option-actions"><button type="button" onClick={() => onOpen(c.id, false)} aria-label={`View clinic details for ${c.name}`}>View clinic <ArrowRight size={14} aria-hidden="true" /></button><button type="button" onClick={() => onOpen(c.id, true)} aria-label={`View map for ${c.name}`}><MapPin size={14} aria-hidden="true" /> View map</button></div></div></div></th>)}</tr></thead><tbody key={`${section}-${differencesOnly}`}>{visibleFields.length ? visibleFields.map(field => <tr key={field.label} className={different(field) ? "ds-clinic-row-different" : ""}><th scope="row">{field.label}</th>{rows.map(c => <td key={c.id}>{field.render(c)}</td>)}</tr>) : <tr><td colSpan={rows.length + 1}><div className="ds-clinic-compare-empty"><Check size={22} aria-hidden="true" /><strong>No differences in these details</strong><p>The selected clinics have matching published values in this section.</p><button type="button" className="ds-clinic-clear" onClick={() => setDifferencesOnly(false)}>Show all details in this section</button></div></td></tr>}</tbody></table></div>
    <p className="ds-clinic-compare-footnote"><ShieldCheck size={17} aria-hidden="true" /> Published information can change. Ratings use the labelled sources and dates; they do not establish better clinical care. Confirm availability with your chosen clinic.</p>
  </div>;
}

export function ClinicsPage() {
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<string[]>([]);
  const [modal, setModal] = useState<Modal>(null);
  const search = (params.get("search") ?? "").slice(0, 200);
  const city = ["Islamabad", "Rawalpindi"].includes(params.get("city") ?? "") ? params.get("city")! : "";
  const sort = params.get("sort") ?? "name";
  const filtered = filterClinics(clinics, { search, city, category: "", sort });
  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const page = Math.max(1, Math.min(totalPages, Number.parseInt(params.get("page") ?? "1", 10) || 1));
  const visible = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const compared = selected.map(id => clinics.find(c => c.id === id)).filter((c): c is Clinic => Boolean(c));
  const active = modal?.kind === "clinic" ? clinics.find(c => c.id === modal.id) : undefined;
  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    next.delete("category"); // Legacy category URLs must not leave an invisible filter.
    if (value) next.set(key, value); else next.delete(key);
    if (key !== "page") next.delete("page");
    setParams(next, { replace: key === "search" });
  }
  function toggle(id: string) { setSelected(previous => previous.includes(id) ? previous.filter(item => item !== id) : previous.length < 3 ? [...previous, id] : previous); }
  return <div className="ds-clinics">
    <div className="ds-clinic-intro">
    <header className="ds-clinic-hero">
      <div className="ds-clinic-hero-copy"><p className="ds-eyebrow">Your twin-city care directory</p><h1>Care, closer<br />to <em>home.</em></h1><p>Explore skin and aesthetic clinics in Islamabad and Rawalpindi. Find the details, compare your options, and plan your visit.</p><div className="ds-clinic-hero-tags"><span><MapPin size={14} aria-hidden="true" /> Two cities</span><span><Building2 size={14} aria-hidden="true" /> {clinics.length} listed locations</span></div></div>
      <div className="ds-clinic-hero-art" aria-hidden="true">
        <img className="ds-clinic-pakistan-outline" src="/images/pakistan-outline.svg" alt="" width="360" height="400" decoding="async" />
        <span className="ds-clinic-orbit" /><span className="ds-clinic-orbit ds-clinic-orbit--two" />
        <svg viewBox="0 0 400 250" fill="none"><path d="M0 55 130 85 220 20 400 70M-10 160 120 120 210 195 410 150M100 0 145 100 110 260M300 0 250 120 310 250" stroke="currentColor" strokeWidth="1" /><path className="ds-clinic-route-line" d="M110 80C155 150 240 80 285 172" stroke="currentColor" strokeWidth="2" strokeDasharray="5 7" /></svg>
        <span className="ds-clinic-city-point ds-clinic-city-point--islamabad"><MapPin size={24} /><strong>Islamabad</strong><small>30 locations</small></span><span className="ds-clinic-city-point ds-clinic-city-point--rawalpindi"><MapPin size={24} /><strong>Rawalpindi</strong><small>30 locations</small></span><span className="ds-clinic-art-note">A little clarity. A closer connection.</span>
      </div>
    </header>
    <div className="ds-clinic-directory-note"><ShieldCheck size={19} aria-hidden="true" /><p>Independent public listings, separate from DermaSoul’s approved doctor network. Contact these clinics directly. Listings and reviews are not endorsements or verification of professional registration.</p></div>
    </div>
    <section className="ds-clinic-filters" aria-label="Find a clinic"><div className="ds-clinic-filter-title"><SlidersHorizontal size={18} aria-hidden="true" /><h2>Find your next step</h2><span>{clinics.length} locations to explore</span></div><div className="ds-clinic-filter-fields">
      <label className="ds-clinic-search-label">Search clinics<span><Search size={18} aria-hidden="true" /><input type="search" value={search} maxLength={200} onChange={e => update("search", e.target.value)} placeholder="Clinic, area, service…" /></span></label>
      <label>City<select value={city} onChange={e => update("city", e.target.value)}><option value="">Both cities</option><option>Islamabad</option><option>Rawalpindi</option></select></label>
      <label>Sort by<select value={["name", "rating", "reviews"].includes(sort) ? sort : "name"} onChange={e => update("sort", e.target.value)}><option value="name">Clinic name</option><option value="rating">Reported rating</option><option value="reviews">Reported review count</option></select></label>
    </div>{search || city || sort !== "name" ? <button type="button" className="ds-clinic-clear" onClick={() => setParams({})}>Clear filters <X size={13} aria-hidden="true" /></button> : null}</section>
    <div className="ds-clinic-results-heading"><p role="status">{filtered.length} {filtered.length === 1 ? "clinic" : "clinics"}{city ? ` in ${city}` : " across both cities"}</p><span id="clinic-compare-help">Select up to 3 clinics to compare</span></div>
    {sort === "rating" || sort === "reviews" ? <p className="ds-clinic-fine">Reported figures have different sources and dates. Higher scores or more reviews do not establish better clinical care. Unavailable figures appear last.</p> : null}
    {visible.length ? <div className="ds-clinic-grid">{visible.map((clinic, index) => <article className={`ds-clinic-card${selected.includes(clinic.id) ? " is-compared" : ""}`} key={clinic.id} style={{ "--clinic-delay": `${Math.min(index, 5) * 35}ms` } as CSSProperties}>
      <div className="ds-clinic-card-visual"><ClinicPhoto clinic={clinic} /><span className="ds-clinic-city-badge"><MapPin size={12} aria-hidden="true" /> {clinic.city}</span></div>
      <div className="ds-clinic-card-content"><p className="ds-clinic-card-category">{clinic.category}</p><h2>{clinic.name}</h2><Rating clinic={clinic} /><p className="ds-clinic-card-rating-label">{clinic.rating?.provider ?? "Review source not established"}</p><p className="ds-clinic-card-address"><MapPin size={15} aria-hidden="true" />{clinic.address}</p><p className="ds-clinic-card-description">{clinic.description}</p><div className="ds-clinic-card-actions"><button type="button" className="ds-clinic-details-button" onClick={() => setModal({ kind: "clinic", id: clinic.id, map: false })}>View clinic <ArrowRight size={16} aria-hidden="true" /></button><button type="button" className="ds-clinic-map-button" aria-label={`View map for ${clinic.name}`} onClick={() => setModal({ kind: "clinic", id: clinic.id, map: true })}><MapPin size={16} aria-hidden="true" /> View map</button></div><label className={`ds-clinic-compare-toggle${selected.includes(clinic.id) ? " is-selected" : ""}`}><input type="checkbox" aria-label={`Compare ${clinic.name}`} aria-describedby="clinic-compare-help" checked={selected.includes(clinic.id)} disabled={!selected.includes(clinic.id) && selected.length >= 3} onChange={() => toggle(clinic.id)} /><span aria-hidden="true">{selected.includes(clinic.id) ? <Check size={15} /> : <GitCompareArrows size={15} />}</span><span>{selected.includes(clinic.id) ? "Added to comparison" : "Add to comparison"}</span>{selected.includes(clinic.id) ? <small>{selected.indexOf(clinic.id) + 1}/3</small> : null}</label></div>
    </article>)}</div> : <div className="ds-clinic-empty"><Search size={32} aria-hidden="true" /><h2>No clinics match those filters</h2><p>Try a different name, area or service, or choose both cities.</p><button className="ds-button" type="button" onClick={() => setParams({})}>Reset filters</button></div>}
    {filtered.length > PAGE_SIZE ? <nav className="ds-clinic-pagination" aria-label="Clinic pages"><button type="button" disabled={page === 1} onClick={() => update("page", String(page - 1))}><ChevronLeft size={16} aria-hidden="true" /> Previous</button><span>Page {page} of {totalPages}</span><button type="button" disabled={page === totalPages} onClick={() => update("page", String(page + 1))}>Next <ChevronRight size={16} aria-hidden="true" /></button></nav> : null}
    <p className="ds-clinic-footer-note">Details researched {clinics[0]?.checkedAt}. Clinic photographs, clinician portraits and official logos are labelled separately. Confirm opening times and the correct branch before travelling. Missing images and ratings are shown explicitly.</p>
    {selected.length ? <aside className="ds-clinic-compare-tray" aria-label="Selected clinics"><div><GitCompareArrows aria-hidden="true" size={19} /><strong>{selected.length}/3 selected</strong></div><div className="ds-clinic-selected-names">{compared.map(c => <button type="button" key={c.id} onClick={() => toggle(c.id)} aria-label={`Remove ${c.name} from comparison`}><span>{c.name}</span><X size={14} aria-hidden="true" /></button>)}</div><button type="button" className="ds-button" disabled={selected.length < 2} onClick={() => setModal({ kind: "compare" })}>Compare{selected.length < 2 ? " (select 2+)" : " clinics"}</button><button type="button" className="ds-clinic-clear" onClick={() => setSelected([])}>Clear</button></aside> : null}
    {modal ? <ClinicDialog viewKey={modal.kind === "clinic" ? `${modal.id}-${modal.map}` : "comparison"} title={modal.kind === "compare" ? "Your clinics, side by side" : active?.name ?? "Clinic details"} headingDetails={modal.kind === "clinic" && active ? <div className="ds-clinic-heading-rating"><Rating clinic={active} /><span>{active.rating?.provider ?? "Rating source not available"}</span></div> : undefined} wide={modal.kind === "compare"} onClose={() => setModal(null)}>{modal.kind === "compare" ? <Comparison rows={compared} onOpen={(id, map) => setModal({ kind: "clinic", id, map, fromComparison: true })} onChangeSelection={() => setModal(null)} /> : active ? <>{modal.fromComparison ? <div className="ds-clinic-return-comparison"><button type="button" className="ds-clinic-back" onClick={() => setModal({ kind: "compare" })}><ArrowLeft size={16} aria-hidden="true" /> Back to comparison</button></div> : null}<ClinicDetails key={active.id} clinic={active} map={modal.map} onMap={map => setModal({ kind: "clinic", id: active.id, map, fromComparison: modal.fromComparison })} /></> : null}</ClinicDialog> : null}
  </div>;
}
