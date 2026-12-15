import { Link } from "react-router-dom";
import { LEGAL_EMAIL, LegalLayout, type LegalSection } from "../components/layout/LegalLayout";

const sections: LegalSection[] = [
  { id: "terms-service", title: "About these terms", content: <>
    <p>These terms describe use of DermaSoul, an academic dermatology-support project operated by the DermaSoul project team. They apply to the website, accounts, assessments, educational library, care assistant, sharing and appointment features. The project contact is Arwad Rashique at <a href={`mailto:${LEGAL_EMAIL}`}>{LEGAL_EMAIL}</a>.</p>
    <p>Please read these terms before creating an account or submitting information. If you do not agree, do not create an account or submit assessments. The <Link to="/privacy">Privacy policy</Link> explains data handling; it is not blanket consent to every possible use of your health information.</p>
  </> },
  { id: "terms-health", title: "Educational support, not a diagnosis", content: <>
    <p>DermaSoul provides AI-assisted information to help you understand and organize skin concerns. It cannot confirm or rule out a disease, replace an examination, prescribe treatment or guarantee that a photo contains a condition. Image checks, risk rules, source retrieval and the care assistant can all make mistakes.</p>
    <p>A confidence score is a model output, not a proven probability that you have a disease. Results can vary with lighting, image quality, skin tone, symptoms and conditions not represented in the training data. A low-risk or normal-looking result does not establish that you are healthy.</p>
    <p>Discuss health concerns and any treatment or OTC product with a qualified professional. Do not delay care or stop prescribed treatment because of this app. For an emergency or rapidly worsening symptoms, seek appropriate urgent medical help; do not wait for an analysis or doctor response here.</p>
  </> },
  { id: "terms-accounts", title: "Eligibility and account responsibilities", content: <>
    <p>The demonstration is intended for adults aged 18 and over. Use an email address you control, provide information honestly and keep your password and device secure. Do not impersonate a doctor, another patient or an administrator. Verification of an email address does not verify a person’s medical credentials.</p>
    <p>Use your own account and sign out on shared devices. Tell us if you believe your account was compromised. Doctor and administrator permissions are assigned through the project’s approval controls; having an ordinary account does not authorize access to private cases.</p>
  </> },
  { id: "terms-uploads", title: "Photos, symptoms and acceptable use", content: <>
    <p>Submit only information and images you are entitled to provide. For this demonstration, use your own skin images or permitted non-identifying test material. Avoid other people’s identifiable information, children’s images, unrelated personal documents or unnecessary intimate detail.</p>
    <p>You retain rights you have in your uploads. You give the project the limited permission needed to receive, store and process them for the features you request, and to show them to the approved doctor when you separately confirm sharing. This does not transfer ownership or give blanket permission for model training.</p>
    <ul><li>Do not upload unlawful, abusive or malicious material.</li><li>Do not attempt to bypass access checks, request another user’s records or exploit the service.</li><li>Do not automate excessive requests, disrupt queues or evade request limits.</li><li>Do not publish private case information or copy content in ways that violate another person’s rights.</li></ul>
  </> },
  { id: "terms-doctors", title: "Doctor reviews and appointments", content: <>
    <p>Sharing an assessment requires the choice and confirmation shown in the app. Review what you share, select the intended doctor and check the case status. Stopping sharing affects future access through the service; it cannot undo information already read or downloaded.</p>
    <p>A review request is not a promise of a response within a particular time. A requested appointment is not confirmed until the displayed workflow confirms it. Check its current status and contact the provider when necessary. The app does not itself guarantee a video call, treatment, clinician availability or the suitability of advice.</p>
    <p>Professionals remain responsible for their own advice and practice. Patients should independently confirm a provider’s credentials and arrange any clinical care directly. Doctors must access only authorized cases and protect information they receive.</p>
  </> },
  { id: "terms-directory", title: "Clinic listings and external services", content: <>
    <p>The Islamabad and Rawalpindi directory contains independent public listings, separate from the app’s approved-doctor review network. Inclusion, comparison order, photographs or a displayed rating are not an endorsement or verification of professional registration.</p>
    <p>Addresses, hours, contacts, ratings and review previews can be incomplete or out of date. Reported ratings are not necessarily live Google figures. Confirm the branch, services, costs, accessibility and appointment arrangements directly with a clinic before travelling or paying.</p>
    <p>Google Maps, Google sign-in, linked websites and third-party services have their own terms and privacy practices. Opening a map connects to Google. Directions are provided by Google and should be checked against actual conditions.</p>
  </> },
  { id: "terms-content", title: "Content and service limitations", content: <>
    <p>You may use app guidance and your downloaded reports for personal educational purposes and discussions with a professional. Respect the rights and attribution of third-party photographs, articles, reviews and model or dataset providers; their inclusion does not grant unrestricted redistribution rights.</p>
    <p>This is a demonstration project and may be stopped, changed, unavailable or slow. Queues and capacity limits can delay assessments. Keep your own copies of information you need; DermaSoul is not a guaranteed clinical record archive or emergency communication channel.</p>
    <p>We aim to operate the project responsibly, but cannot promise error-free outputs, uninterrupted availability or absolute security. Nothing in these terms excludes rights or responsibility that applicable law does not allow to be excluded.</p>
  </> },
  { id: "terms-ending", title: "Ending use, changes and contact", content: <>
    <p>You can stop using the service and use the account-deletion controls described in the <Link to="/privacy#privacy-retention">Privacy policy</Link>. Accounts may be restricted or suspended to address abuse, security concerns or project closure. Where practical, important service changes will be communicated; continued availability is not guaranteed.</p>
    <p>Updates will appear on this page with a revised date. For concerns about these terms, a listing, access or your data, contact <a href={`mailto:${LEGAL_EMAIL}`}>{LEGAL_EMAIL}</a>. Applicable law determines your rights and any dispute; these terms do not claim to remove mandatory protections.</p>
  </> },
];

export function TermsPage() {
  return <LegalLayout kind="terms" title="Terms & conditions" description="Clear expectations for using DermaSoul thoughtfully and responsibly." summary={<><h2>Before you begin</h2><p>DermaSoul offers educational support. AI results can be wrong, clinical care belongs with qualified professionals, and your account gives you access only to information you are authorized to see.</p></>} sections={sections} />;
}
