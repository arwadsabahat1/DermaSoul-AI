import { useCallback } from "react";
import { Link } from "react-router-dom";
import toast from "react-hot-toast";
import {
  CalendarDays,
  Check,
  ClipboardList,
  MessageCircle,
  RefreshCw,
  Sparkles,
  Stethoscope,
} from "lucide-react";
import { fetchConsultations } from "../api/consultations";
import {
  readReviewNotification,
  reviewStatusLabel,
} from "../api/doctorReviews";
import {
  caseWaitingLabel,
  fetchPatientDashboard,
  type AttentionItem,
} from "../api/patientDashboard";
import { useLiveResource } from "../hooks/useLiveResource";
import { ConsultationPhoto } from "../components/ui/ConsultationPhoto";
import { Button } from "../components/ui/Button";
import { StateBanner } from "../components/ui/StateBanner";
import { riskStyles } from "../lib/risk";
import { AnalysisJobs } from "../components/AnalysisJobs";
import { CareArtwork } from "../components/ui/CareArtwork";
import { RevealText } from "../components/ui/RevealText";
import { CountUp } from "../components/ui/CountUp";

function attentionLink(item: AttentionItem) {
  return `/app/reviews/${item.review_id}${item.kind === "question" ? "?questions=unanswered#questions" : item.kind === "correction" ? "#corrections" : "#feedback"}`;
}

export function DashboardPage() {
  const load = useCallback(async () => {
    const [dashboard, recent] = await Promise.all([
      fetchPatientDashboard(),
      fetchConsultations(4, 0),
    ]);
    return { dashboard, recent };
  }, []);
  const { data, loading, error, refreshError, updatedAt, reload } =
    useLiveResource(load);
  const dashboard = data?.dashboard;
  const appointment = dashboard?.next_appointment;
  const starts = appointment ? new Date(appointment.starts_at) : null;
  return (
    <div className="ds-dashboard">
      <header className="ds-dashboard-header">
        <div>
          <p className="ds-eyebrow">A little clarity. A little care.</p>
          <h1 className="ds-display"><RevealText>My dashboard</RevealText></h1>
          <p>
            Your next steps, doctor reviews, and appointments. All together.
          </p>
        </div>
      </header>
      <section
        className="ds-dashboard-hero"
        aria-labelledby="dashboard-hero-title"
      >
        <CareArtwork className="ds-dashboard-art" />
        <div>
          <p className="ds-eyebrow">Start with your skin</p>
          <h2 id="dashboard-hero-title" className="ds-display">
            A clearer picture.
            <br />A more informed next step.
          </h2>
          <p>
            Capture what you’re noticing, explore AI-assisted insights, and
            share your assessment with a dermatologist when you’re ready.
          </p>
        </div>
        <Link to="/app/analyze" className="ds-button ds-button--light">
          <Sparkles size={18} aria-hidden="true" />
          Start a new analysis
        </Link>
      </section>
      <div className="ds-update-row">
        <p>
          {updatedAt
            ? `Updated ${updatedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · Updates automatically`
            : "Updates automatically while this page is open"}
        </p>
        <Button variant="ghost" disabled={loading} onClick={reload}>
          <RefreshCw size={15} aria-hidden="true" />
          Refresh dashboard
        </Button>
      </div>
      {loading && <p role="status">Loading your dashboard…</p>}
      {error && (
        <StateBanner tone="error">
          {error}{" "}
          <button className="underline" onClick={reload}>
            Try again
          </button>
        </StateBanner>
      )}
      {refreshError && <StateBanner tone="info">{refreshError}</StateBanner>}
      {dashboard && (
        <>
          <div
            className="ds-dashboard-stats"
            aria-label="Your care at a glance"
          >
            {[
              [
                "Questions awaiting your answer",
                dashboard.unanswered_questions,
              ],
              ["New feedback updates", dashboard.new_feedback],
              ["Open review requests", dashboard.active_review_count],
            ].map(([label, count]) => (
              <div className="ds-stat" key={label}>
                <CountUp value={Number(count)} />
                <span>{label}</span>
              </div>
            ))}
          </div>
          <div className="ds-dashboard-grid">
            <section aria-labelledby="attention-heading" className="ds-card">
              <div className="ds-card-heading">
                <h2 id="attention-heading">Needs your attention</h2>
                <MessageCircle
                  size={20}
                  className="text-teal"
                  aria-hidden="true"
                />
              </div>
              {dashboard.attention.length ? (
                <ul>
                  {dashboard.attention.map((item) => (
                    <li key={item.id} className="ds-attention-item">
                      <h3>
                        {item.kind === "question"
                          ? `${item.question_count} question${item.question_count === 1 ? "" : "s"} waiting for your answer`
                          : item.kind === "correction"
                            ? "A dated correction is available"
                            : "New doctor feedback is available"}
                      </h3>
                      <p>{item.doctor_name}</p>
                      <Link
                        className="ds-link"
                        to={attentionLink(item)}
                        onClick={() => {
                          if (item.notification_id)
                            void readReviewNotification(
                              item.notification_id,
                            ).catch(() =>
                              toast.error(
                                "Could not mark this update as read. You can still open the feedback.",
                              ),
                            );
                        }}
                      >
                        {item.kind === "question"
                          ? "Answer question"
                          : item.kind === "correction"
                            ? "Read correction"
                            : "Read feedback"}
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="ds-empty">
                  <Check aria-hidden="true" />
                  <div>
                    <h3>You’re all caught up.</h3>
                    <p>
                      No unanswered doctor questions or unread feedback right
                      now. New updates will appear here.
                    </p>
                  </div>
                </div>
              )}
              <Link to="/app/notifications" className="ds-link">
                View all updates
              </Link>
            </section>
            <section
              aria-labelledby="next-appointment-heading"
              className="ds-card"
            >
              <div className="ds-card-heading">
                <h2 id="next-appointment-heading">Next appointment</h2>
                <CalendarDays
                  size={20}
                  className="text-teal"
                  aria-hidden="true"
                />
              </div>
              {appointment && starts ? (
                <>
                  <span
                    className={`ds-pill${appointment.status === "requested" ? " ds-pill--warm" : ""}`}
                  >
                    {appointment.status === "confirmed"
                      ? "Confirmed"
                      : "Requested · Awaiting confirmation"}
                  </span>
                  <div className="ds-appointment">
                    <div className="ds-date-tile" aria-hidden="true">
                      <small>
                        {starts.toLocaleDateString([], { month: "short" })}
                      </small>
                      <b>{starts.getDate()}</b>
                    </div>
                    <div>
                      <h3>{appointment.doctor_name}</h3>
                      <p>
                        {starts.toLocaleString([], {
                          dateStyle: "medium",
                          timeStyle: "short",
                        })}{" "}
                        –{" "}
                        {new Date(appointment.ends_at).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </p>
                      <p className="capitalize">
                        {appointment.mode.replaceAll("_", " ")}
                      </p>
                    </div>
                  </div>
                  <p className="text-xs leading-relaxed text-forest-900/80">
                    Times shown in{" "}
                    {Intl.DateTimeFormat().resolvedOptions().timeZone}.
                  </p>
                  {appointment.status === "requested" && (
                    <p className="mt-3 text-sm text-forest-900/80">
                      Your doctor has not confirmed this appointment yet.
                    </p>
                  )}
                </>
              ) : (
                <div className="ds-empty">
                  <CalendarDays aria-hidden="true" />
                  <div>
                    <h3>Room for your next conversation.</h3>
                    <p>
                      No upcoming appointments. Request a time from an accepted
                      shared case when your doctor has availability.
                    </p>
                  </div>
                </div>
              )}
              <Link to="/app/appointments" className="ds-link">
                View appointments
              </Link>
            </section>
          </div>
          <section aria-labelledby="active-reviews-heading" className="ds-card">
            <div className="ds-card-heading">
              <h2 id="active-reviews-heading">Active review requests</h2>
              <Link to="/app/reviews" className="ds-link">
                View all reviews
              </Link>
            </div>
            {dashboard.active_reviews.length ? (
              <ul>
                {dashboard.active_reviews.map((review) => (
                  <li key={review.id} className="ds-review-row">
                    <span className="ds-avatar" aria-hidden="true">
                      <Stethoscope size={19} />
                    </span>
                    <div>
                      <h3>{review.doctor_name}</h3>
                      <p>{caseWaitingLabel(review)}</p>
                      <small>
                        {reviewStatusLabel(review.status)}
                        {review.latest_activity_at
                          ? ` · Last activity ${new Date(review.latest_activity_at).toLocaleString()}`
                          : ""}
                      </small>
                    </div>
                    <Link to={`/app/reviews/${review.id}`} className="ds-link">
                      Open case
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="ds-empty">
                <Stethoscope aria-hidden="true" />
                <div>
                  <h3>Your care team starts here.</h3>
                  <p>
                    No active review requests. Open a saved assessment from your
                    history to share it with an approved dermatologist.
                  </p>
                  <Link to="/app/doctors" className="ds-link">
                    Explore dermatologists
                  </Link>
                </div>
              </div>
            )}
            {dashboard.active_review_count >
              dashboard.active_reviews.length && (
              <p className="mt-4 text-xs text-forest-900/80">
                Showing your {dashboard.active_reviews.length} most recently
                active cases.
              </p>
            )}
          </section>
        </>
      )}
      <div className="ds-dashboard-grid">
        <AnalysisJobs />
        {data && (
          <section
            aria-labelledby="recent-assessments-heading"
            className="ds-card"
          >
            <div className="ds-card-heading">
              <h2 id="recent-assessments-heading">Recent assessments</h2>
              <Link to="/app/consultations" className="ds-link">
                View history ({data.recent.total})
              </Link>
            </div>
            {data.recent.items.length ? (
              data.recent.items.map((item) => (
                <Link
                  key={item.id}
                  to={`/app/consultations/${item.id}`}
                  className="ds-recent-row"
                >
                  <div className="ds-recent-photo">
                    <ConsultationPhoto consultationId={item.id} />
                  </div>
                  <div className="ds-recent-copy">
                    <p>AI suggested condition</p>
                    <h3>{item.predicted_disease}</h3>
                    <p>{new Date(item.created_at).toLocaleDateString()}</p>
                  </div>
                  <span className={`ds-pill ${riskStyles(item.risk_level)}`}>
                    {item.risk_level}
                  </span>
                </Link>
              ))
            ) : (
              <div className="ds-empty">
                <ClipboardList aria-hidden="true" />
                <div>
                  <h3>A fresh start.</h3>
                  <p>
                    You haven’t saved an assessment yet. Start a new analysis
                    when you’re ready.
                  </p>
                </div>
              </div>
            )}
          </section>
        )}
      </div>
      <nav aria-label="Dashboard quick actions" className="ds-quick-actions">
        <Link to="/app/analyze" className="ds-link">
          Start a new analysis
        </Link>
        <Link to="/app/reviews" className="ds-link">
          View all reviews
        </Link>
        <Link to="/app/appointments" className="ds-link">
          View appointments
        </Link>
        <Link to="/app/profile" className="ds-link">
          My profile
        </Link>
      </nav>
    </div>
  );
}
