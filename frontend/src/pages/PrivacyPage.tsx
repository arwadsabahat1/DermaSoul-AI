import { Link } from "react-router-dom";
import { LEGAL_EMAIL, LegalLayout, type LegalSection } from "../components/layout/LegalLayout";

const sections: LegalSection[] = [
  { id: "privacy-scope", title: "Who we are", content: <>
    <p>DermaSoul is an academic dermatology-support project operated by the DermaSoul project team, with Arwad Rashique as the project contact. This notice describes personal information handled through this website and its account, assessment, care-assistant and dermatologist-review features.</p>
    <p>The public demonstration uses AWS hosting. A locally run copy processes information on the computer and database running that copy; local and hosted accounts and records are separate. DermaSoul is an educational support tool, not an emergency service or a replacement for professional medical care.</p>
  </> },
  { id: "privacy-data", title: "Information we handle", content: <>
    <ul>
      <li><strong>Account information:</strong> email address, password hash, account role and status, verification details, session records and account-security events. We store a hash rather than your readable password.</li>
      <li><strong>Profile information you provide:</strong> name and optional demographic, skin, allergy and medical-history details.</li>
      <li><strong>Assessments:</strong> uploaded or captured skin images, symptom descriptions, optional context, analysis-job details, model outputs, risk cues, educational guidance and saved consultation records.</li>
      <li><strong>Care interactions:</strong> sharing permissions, dermatologist requests and feedback, case messages, follow-up updates and photos, appointments and notifications.</li>
      <li><strong>Technical information:</strong> IP address, request times, browser/request metadata and operational or security logs needed to run and protect the service. Hosting and email providers may also keep service logs.</li>
    </ul>
    <p>Skin photos and symptom descriptions can reveal sensitive health information. Upload only what is needed, avoid identifying backgrounds or documents, and use images you have permission to provide. Camera access requires your browser permission; selecting a photo or previewing it does not itself start an analysis.</p>
  </> },
  { id: "privacy-use", title: "Why we use it", content: <>
    <p>We use information to create and secure accounts; verify email addresses and process password resets; run requested image and symptom assessments; save and retrieve your history; provide relevant educational guidance; support doctor sharing and appointments; send service notifications; and diagnose faults and prevent abuse.</p>
    <p>The assessment pipeline runs on the application server using its installed models. Uploading an image does not train those models or automatically add the image to a training dataset. The current care assistant uses curated guidance and permitted record lookups; it does not send your questions to an external generative-LLM API.</p>
    <p>We do not sell personal information or use it for targeted advertising. Any future use of identifiable assessment material for research or model training would need a separate explanation and appropriate permission; it is not permission granted by simply using the app.</p>
  </> },
  { id: "privacy-sharing", title: "Who can receive information", content: <>
    <p><strong>Approved doctors:</strong> when you choose a doctor and confirm sharing, the selected doctor can access the case information made available by that workflow, including assessment details, related images, messages and follow-up information. You can use the case controls to withdraw sharing. Withdrawal limits future access through DermaSoul; it cannot recall information already read or saved outside the app.</p>
    <p><strong>Project operators:</strong> authorized administrators and server operators may access information as needed for service administration, security and troubleshooting. Access controls limit ordinary users to the records they are allowed to see; this does not mean that server operators are technically unable to access stored data.</p>
    <p><strong>Infrastructure and delivery providers:</strong> AWS hosts the public demonstration, and the configured email provider processes recipients and message content for verification, reset and service emails. Providers may process data outside Pakistan. Someone you choose to email or call directly receives the information you send them.</p>
    <p>Information may also need to be disclosed where required by applicable law or to address a legitimate security incident. The public clinic directory is separate from the approved-doctor sharing network; opening a listing does not automatically share your assessment with that clinic.</p>
  </> },
  { id: "privacy-google", title: "Google and external services", content: <>
    <p><strong>Google sign-in:</strong> if enabled and chosen, Google authenticates you and supplies identity information. DermaSoul validates the sign-in token and uses the Google account identifier, email and verification status to create or link your account; a supplied name may populate your profile. We do not receive your Google password or request access to your Gmail inbox or Google Drive. The Google sign-in component contacts Google when it loads on an account page.</p>
    <p><strong>Maps and directions:</strong> opening a clinic map view loads an embedded Google Map automatically. Google receives the network information needed to serve that map, such as your IP address and browser information, and may use its own cookies or storage. If you enter a starting point and choose directions, that text is included in the Google Maps link. You can browse clinic details without opening the map.</p>
    <p>External websites and any externally hosted images can also receive connection information when visited or loaded. Their handling is governed by their own notices. See <a href="https://policies.google.com/privacy" target="_blank" rel="noopener noreferrer">Google’s Privacy Policy</a> and <a href="https://aws.amazon.com/privacy/" target="_blank" rel="noopener noreferrer">AWS’s Privacy Notice</a>.</p>
  </> },
  { id: "cookies", title: "Cookies and browser storage", content: <>
    <p>Cookies are small values your browser stores and sends back to a website. DermaSoul uses first-party security cookies to keep you signed in and protect browser requests against cross-site request forgery (CSRF).</p>
    <div className="ds-legal-cookie-list">
      <p><strong>Session cookie</strong><code>__Host-dermasoul_session</code><span>Identifies your revocable signed-in session. The local-development name is <code>dermasoul_session</code>. Its expiry depends on the configured session duration; logout or revocation can end access earlier.</span></p>
      <p><strong>Pre-login security cookie</strong><code>__Host-dermasoul_csrf</code><span>Supports CSRF protection before sign-in. The local-development name is <code>dermasoul_csrf</code>. It has a one-hour lifetime and is cleared on successful sign-in.</span></p>
    </div>
    <p>These cookies are HttpOnly, use SameSite protection, and are marked Secure in the production configuration. Local development uses HTTP-compatible cookies. Blocking essential cookies prevents account features from working.</p>
    <p>The current application does not include first-party advertising or analytics trackers. Optional third-party services, including Google sign-in and Maps, have their own storage behaviour. This notice is information, not a claim that a cookie-consent system blocks those services. There is currently no site-wide optional-cookie preference manager.</p>
    <p>Care-assistant messages and selected context are held in browser memory rather than saved as a persistent chat transcript by the current assistant. Its record explanations can make authenticated requests for the assessment or case you select. Route/account changes or a reload clear that in-memory conversation. Case messages deliberately sent to a doctor are a separate, stored feature.</p>
  </> },
  { id: "privacy-retention", title: "Keeping and deleting information", content: <>
    <p>Saved profiles, assessments and care records are retained to support your account and history until removed through the available controls or by the project operator. There is currently no fixed automatic expiry for saved consultation history. Temporary jobs, security records and operational logs have separate technical cleanup rules.</p>
    <p>You can delete individual assessments from Assessment history. My profile provides password-confirmed account deletion, which removes the account, profile, consultation records and associated stored analysis images from active application storage. If you cannot use deletion—for example, a Google-only account without a usable password—contact us for help verifying and handling your request.</p>
    <p>Deletion from active storage does not promise immediate erasure from every backup, security log, previously delivered email or copy already obtained by a recipient. Backup rotation and log-retention periods are not yet fixed in this notice; contact us for the current deployment’s arrangements. We do not promise a deletion deadline that has not been established.</p>
  </> },
  { id: "privacy-choices", title: "Your choices and security", content: <>
    <p>You can update profile details, choose what optional context to provide, review your saved information, manage sharing and use deletion controls. You may contact <a href={`mailto:${LEGAL_EMAIL}`}>{LEGAL_EMAIL}</a> to request access, correction, a copy of your information or deletion assistance. We may need to verify account ownership. Available rights and any lawful exceptions depend on applicable law.</p>
    <p>Protections include password hashing, role and ownership checks, revocable HttpOnly sessions, CSRF checks and HTTPS in the public production configuration. No online service can guarantee absolute security. Do not share passwords or session links, and contact us if you suspect unauthorized access.</p>
    <p>The demonstration is intended for adults aged 18 and over. Please do not submit children’s identifiable photos or health records. If you believe a child’s information was submitted, contact the project team.</p>
  </> },
  { id: "privacy-updates", title: "Updates to this notice", content: <>
    <p>We will update this page and its date when described practices change. Material new uses of sensitive information should be explained before that use begins, with additional permission where needed. Read the <Link to="/terms">Terms & conditions</Link> for the rules and limitations of using the service.</p>
  </> },
];

export function PrivacyPage() {
  return <LegalLayout kind="privacy" title="Privacy policy" description="How your information supports your care space—and the choices you have." summary={<><h2>The essentials</h2><p>Your skin images and symptoms support the assessments you request. Sharing with a doctor is a separate choice. You can manage your history and ask us about your data. Google services and backups have additional considerations explained below.</p></>} sections={sections} />;
}
