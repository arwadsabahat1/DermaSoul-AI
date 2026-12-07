# Enable Google sign-in and password-reset email

The flows are implemented. Google sign-in stays unavailable until `GOOGLE_CLIENT_ID` is set. Reset requests stay unavailable until outgoing email is enabled. Ordinary email/password sign-in continues to work.

## Google sign-in

1. Open [Google Auth Platform](https://console.cloud.google.com/auth/clients), create or select a project, and configure its branding and audience. If the project is in testing mode, add the accounts you will use for testing.
2. Create an OAuth client with application type **Web application**.
3. Add each frontend origin you actually use to **Authorized JavaScript origins**, for example:
   - `http://localhost:5173`
   - `http://127.0.0.1:5173`
   - Your production HTTPS website origin.
4. Put the public web client ID in `backend/.env`:

   ```dotenv
   GOOGLE_CLIENT_ID=YOUR_WEB_CLIENT_ID.apps.googleusercontent.com
   ```

5. Ensure `BACKEND_CORS_ORIGINS` includes those frontend origins. Restart the backend and reload the login page.

This integration uses the Google Identity Services JavaScript callback flow. It does not need a Google client secret, a redirect URI, or access to Gmail messages. Use the **Continue with Google** button on login or registration. Gmail and Google Workspace identities are supported.

An existing password account requires its current DermaSoul password once before Google is connected. Later Google sign-ins use the connected Google identity. Existing profiles, saved consultations, roles and passwords are retained. A new Google user receives a normal user account and profile. A Google-created account can establish a password using the reset-email flow.

Official setup reference: [Google Identity Services setup](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid).

## Password-reset email

Configure a sender in `backend/.env`. For the existing Gmail SMTP configuration:

```dotenv
FRONTEND_BASE_URL=http://localhost:5173
SMTP_ENABLED=true
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USE_TLS=true
SMTP_USERNAME=your-sender@gmail.com
SMTP_PASSWORD=YOUR_GOOGLE_APP_PASSWORD
SMTP_FROM_EMAIL=your-sender@gmail.com
PASSWORD_RESET_EXPIRE_MINUTES=30
PASSWORD_RESET_REQUESTS_PER_HOUR=3
```

For Gmail, enable 2-Step Verification and create an [App Password](https://support.google.com/accounts/answer/185833). Use that app password for `SMTP_PASSWORD`. Enter it directly in your local environment file; do not commit or share it. Other SMTP providers can be configured using their own host, port and credentials.

`FRONTEND_BASE_URL` must match the website origin where users open reset links. Use HTTPS for production; HTTP is accepted only for localhost/loopback development. It must have no path, query, fragment or credentials.

Restart the backend. Open **Forgot password?** on the login page, request a link for an account you control, then open the email and choose a new password. Unknown and disabled accounts receive the same conditional confirmation as active accounts.

Links expire after 30 minutes by default and work once. A replacement request invalidates earlier links. A successful reset revokes all previous sessions and requires a fresh login. Password changes also invalidate outstanding reset links. The token travels in the email link's URL fragment and is removed from the page URL after capture. If you reload the reset form, reopen the email link.

## Database deployment

The connected local database is migrated as part of this implementation. For another existing PostgreSQL deployment, run from `backend` before starting the updated backend:

```powershell
.\venv\Scripts\python.exe -m app.scripts.migrate_google_and_password_reset
```

The additive, idempotent migration adds nullable `users.google_subject`, a unique index, and `auth_challenges` with expiry/user indexes. Challenge tokens are stored as hashes. No existing passwords, users or consultation data are rewritten. No additional Python or frontend package is required.

## Verification scope

The backend regression suite checks actual RSA signature verification with signed test tokens, rejected claims/signatures, browser-bound nonces, account linking, account limits, reset expiry/reuse and session revocation. PostgreSQL tests cover concurrent account creation and reset requests. Browser tests use a local SMTP receiver and a test Google SDK callback with signed identities; they do not use a real Google account.

After configuring your real client ID and email sender, complete one real Google sign-in and one delivered reset email to verify Google origin settings and email-provider delivery.
