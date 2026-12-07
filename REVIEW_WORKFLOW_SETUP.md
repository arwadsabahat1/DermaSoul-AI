# Review workflow operation and deployment

The review workflow includes request acceptance/declining, case questions and answers, dated corrections, consent-based progress updates/photos, appointment scheduling, email retries and an admin activity history.

## Database upgrade

Use PostgreSQL for deployment. Booking conflicts, patient overlap protection and concurrent email delivery were tested against PostgreSQL.

Back up the database through your database provider before deployment. From `backend`, using that deployment's Python environment and database configuration, run:

```sh
python -m app.scripts.migrate_review_workflow
```

This migration extends the existing review tables and creates the collaboration, scheduling and activity tables. It preserves existing reviews and delivery states, uses a short lock timeout, and can be run again. Run it before starting the updated backend against a database that already has the earlier review feature. A fresh database also needs the project's existing schema and earlier migrations; this command does not replace them.

## Email delivery

The backend starts its delivery worker automatically with these defaults:

```dotenv
REVIEW_EMAIL_WORKER_ENABLED=true
REVIEW_EMAIL_POLL_SECONDS=30
REVIEW_EMAIL_MAX_ATTEMPTS=6
```

Failed attempts retry with increasing delays: 30 seconds, 2 minutes, 10 minutes, 30 minutes and 2 hours. Attempts and the next retry time persist in PostgreSQL and survive restarts. After the configured attempt limit, the admin can use **Admin → Review activity → Email delivery → Retry email**. Already accepted emails cannot be manually resent through this control.

Each API worker can run the delivery loop; database locks prevent concurrent workers from delivering the same queued event simultaneously. The API must remain running for delivery to progress. SMTP delivery is at least once: if a process crashes after the mail server accepts an email but before the database commit, a duplicate email is possible. A `sent` status means the SMTP server accepted it, not that the user received or read it.

Keep the existing `SMTP_*` settings configured in the deployment's secret settings. Do not commit SMTP passwords or paste them into this file. If email is disabled, in-app notifications remain available and the queue periodically checks again without consuming attempts.

## Website addresses

For deployment, set the existing settings to your real addresses:

- `FRONTEND_BASE_URL`: frontend HTTPS origin used in email links.
- `BACKEND_CORS_ORIGINS`: allowed frontend origins.
- `PUBLIC_BASE_URL`: backend public address where the existing app requires it.
- Frontend build setting `VITE_API_URL`: backend origin when frontend and API are on different origins. The existing frontend adds `/api` itself.
- Google OAuth client: authorize the deployed frontend origin, keeping the current local origin while local testing is needed.

The existing configuration requires HTTPS for `FRONTEND_BASE_URL` outside localhost. No deployment addresses, secrets or Google configuration were changed by this feature update.

## Images and storage

Original consultation images continue using the existing `UPLOAD_DIR`; mount that directory on persistent storage when hosting. Follow-up photos are size-limited, decoded/validated, resized and saved as JPEG data with their case in PostgreSQL. They are served only through authenticated case endpoints, never public image URLs or email attachments. Include that database storage in backup and capacity planning.

Stopping sharing blocks subsequent doctor access to the case and photos and cancels outstanding appointments for it. Patients retain their own history. Deleting the assessment removes its questions, corrections, progress images and appointments through database cascades. A nonclinical activity history remains, with references to the deleted review cleared.

## Using the feature

- Patients: **History → saved consultation → Send for review**, then **Reviews → View request** for answers, progress and appointment requests.
- Doctors: **Doctor inbox → case → Accept request → Start review**. Ask questions, publish feedback and add dated corrections as needed.
- Doctors publish appointment times under **Appointments → Doctor schedule**. Patients request a slot from an accepted shared case. A request reserves it until confirmation, decline or cancellation. Reschedule by cancelling and requesting a different available slot.
- Times are sent/stored in UTC and shown in the viewer's device timezone. Overlapping slots for a doctor and overlapping active bookings for a patient are rejected.
- Admins: **Admin → Review activity** for access/action history and email delivery status. History begins when this update is activated; earlier access events are not reconstructed.

Video/phone slots schedule a visit; the app does not host calls, take payments or prescribe medication. Public slot instructions should contain general clinic information. Private call details can be shared in the protected appointment confirmation note.
