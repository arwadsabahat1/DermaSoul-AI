import { lazy, Suspense } from "react";
import {
  createBrowserRouter,
  createRoutesFromElements,
  Navigate,
  Outlet,
  Route,
  RouterProvider,
  useParams,
} from "react-router-dom";
import { DraftProvider } from "./contexts/DraftContext";
import { PageLoader } from "./components/ui/PageLoader";
import { Toaster } from "react-hot-toast";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AuthProvider } from "./contexts/AuthContext";
import { RequireAuth } from "./components/RequireAuth";
import { RequireAdmin } from "./components/RequireAdmin";
import { AppShell } from "./components/layout/AppShell";
import { AdminLayout } from "./components/layout/AdminLayout";
import { PublicLayout } from "./components/layout/PublicLayout";
const HomePage = lazy(() =>
  import("./pages/HomePage").then((module) => ({ default: module.HomePage })),
);
const LoginPage = lazy(() =>
  import("./pages/LoginPage").then((module) => ({ default: module.LoginPage })),
);
const RegisterPage = lazy(() =>
  import("./pages/RegisterPage").then((module) => ({
    default: module.RegisterPage,
  })),
);
const ForgotPasswordPage = lazy(() =>
  import("./pages/ForgotPasswordPage").then((module) => ({
    default: module.ForgotPasswordPage,
  })),
);
const ResetPasswordPage = lazy(() =>
  import("./pages/ResetPasswordPage").then((module) => ({
    default: module.ResetPasswordPage,
  })),
);
const VerifyEmailPage = lazy(() =>
  import("./pages/VerifyEmailPage").then((module) => ({
    default: module.VerifyEmailPage,
  })),
);
const AnalyzePage = lazy(() =>
  import("./pages/AnalyzePage").then((module) => ({
    default: module.AnalyzePage,
  })),
);
const ConsultationsPage = lazy(() =>
  import("./pages/ConsultationsPage").then((module) => ({
    default: module.ConsultationsPage,
  })),
);
const ConsultationDetailPage = lazy(() =>
  import("./pages/ConsultationDetailPage").then((module) => ({
    default: module.ConsultationDetailPage,
  })),
);
const ConsultationFaqPage = lazy(() =>
  import("./pages/ConsultationFaqPage").then((module) => ({
    default: module.ConsultationFaqPage,
  })),
);
const ProfilePage = lazy(() =>
  import("./pages/ProfilePage").then((module) => ({
    default: module.ProfilePage,
  })),
);
const EducationPage = lazy(() =>
  import("./pages/EducationPage").then((module) => ({
    default: module.EducationPage,
  })),
);
const EducationDetailPage = lazy(() =>
  import("./pages/EducationDetailPage").then((module) => ({
    default: module.EducationDetailPage,
  })),
);
const ProductsPage = lazy(() =>
  import("./pages/ProductsPage").then((module) => ({
    default: module.ProductsPage,
  })),
);
const ClinicsPage = lazy(() =>
  import("./pages/ClinicsPage").then((module) => ({ default: module.ClinicsPage })),
);
const AboutPage = lazy(() =>
  import("./pages/AboutPage").then((module) => ({ default: module.AboutPage })),
);
const PrivacyPage = lazy(() =>
  import("./pages/PrivacyPage").then((module) => ({ default: module.PrivacyPage })),
);
const TermsPage = lazy(() =>
  import("./pages/TermsPage").then((module) => ({ default: module.TermsPage })),
);
const AdminDashboardPage = lazy(() =>
  import("./pages/AdminDashboardPage").then((module) => ({
    default: module.AdminDashboardPage,
  })),
);
const AdminUsersPage = lazy(() =>
  import("./pages/AdminUsersPage").then((module) => ({
    default: module.AdminUsersPage,
  })),
);
const AdminProductsPage = lazy(() =>
  import("./pages/AdminProductsPage").then((module) => ({
    default: module.AdminProductsPage,
  })),
);
const AdminEducationPage = lazy(() =>
  import("./pages/AdminEducationPage").then((module) => ({
    default: module.AdminEducationPage,
  })),
);
const AdminDermatologistsPage = lazy(() =>
  import("./pages/AdminDermatologistsPage").then((module) => ({
    default: module.AdminDermatologistsPage,
  })),
);
const DoctorsPage = lazy(() =>
  import("./pages/DoctorsPage").then((module) => ({
    default: module.DoctorsPage,
  })),
);
const AdminDoctorAccessPage = lazy(() =>
  import("./pages/AdminDoctorAccessPage").then((module) => ({
    default: module.AdminDoctorAccessPage,
  })),
);
const DoctorReviewsPage = lazy(() =>
  import("./pages/DoctorReviewsPage").then((module) => ({
    default: module.DoctorReviewsPage,
  })),
);
const DoctorReviewDetailPage = lazy(() =>
  import("./pages/DoctorReviewDetailPage").then((module) => ({
    default: module.DoctorReviewDetailPage,
  })),
);
const ReviewNotificationsPage = lazy(() =>
  import("./pages/ReviewNotificationsPage").then((module) => ({
    default: module.ReviewNotificationsPage,
  })),
);
const AppointmentsPage = lazy(() =>
  import("./pages/AppointmentsPage").then((module) => ({
    default: module.AppointmentsPage,
  })),
);
const AdminReviewActivityPage = lazy(() =>
  import("./pages/AdminReviewActivityPage").then((module) => ({
    default: module.AdminReviewActivityPage,
  })),
);
const DashboardPage = lazy(() =>
  import("./pages/DashboardPage").then((module) => ({
    default: module.DashboardPage,
  })),
);
import { RouteScroll } from "./components/RouteScroll";
import { InterfaceEffects } from "./components/InterfaceEffects";

function ConsultationLegacyChatRedirect() {
  const { id } = useParams<{ id: string }>();
  if (!id) return <Navigate to="/app/consultations" replace />;
  return <Navigate to={`/app/consultations/${id}/faq`} replace />;
}

function ApplicationRoot() {
  return (
    <AuthProvider>
      <DraftProvider>
        <RouteScroll />
        <InterfaceEffects />
        <Toaster
          toastOptions={{
            duration: 4200,
            style: {
              background: "#245f54",
              color: "#fafafa",
              borderRadius: "14px",
              fontSize: "0.875rem",
            },
          }}
        />
        <Suspense fallback={<PageLoader />}>
          <Outlet />
        </Suspense>
      </DraftProvider>
    </AuthProvider>
  );
}
function RouteFailure() {
  return (
    <main className="mx-auto max-w-lg space-y-4 p-8" id="main-content">
      <h1 className="ds-display text-3xl">This page could not load</h1>
      <p>
        Check your connection and reload the page. Unsaved changes may need to
        be entered again.
      </p>
      <button className="ds-button" onClick={() => window.location.reload()}>
        Reload page
      </button>
      <a className="ds-link" href="/">
        Return home
      </a>
    </main>
  );
}
const router = createBrowserRouter(
  createRoutesFromElements(
    <Route element={<ApplicationRoot />} errorElement={<RouteFailure />}>
      <Route element={<PublicLayout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/about" element={<AboutPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />
        <Route path="/clinics" element={<ClinicsPage />} />
        <Route path="/conditions" element={<EducationPage />} />
        <Route path="/conditions/:slug" element={<EducationDetailPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
      </Route>

      <Route
        path="/app"
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        <Route index element={<Navigate to="dashboard" replace />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="analyze" element={<AnalyzePage />} />
        <Route path="consultations" element={<ConsultationsPage />} />
        <Route path="consultations/:id" element={<ConsultationDetailPage />} />
        <Route path="consultations/:id/faq" element={<ConsultationFaqPage />} />
        <Route
          path="consultations/:id/chat"
          element={<ConsultationLegacyChatRedirect />}
        />
        <Route path="profile" element={<ProfilePage />} />
        <Route path="products" element={<ProductsPage />} />
        <Route path="doctors" element={<DoctorsPage />} />
        <Route path="clinics" element={<ClinicsPage />} />
        <Route path="reviews" element={<DoctorReviewsPage />} />
        <Route path="reviews/:id" element={<DoctorReviewDetailPage />} />
        <Route path="notifications" element={<ReviewNotificationsPage />} />
        <Route path="appointments" element={<AppointmentsPage />} />
        <Route
          path="admin"
          element={
            <RequireAdmin>
              <AdminLayout />
            </RequireAdmin>
          }
        >
          <Route index element={<Navigate to="stats" replace />} />
          <Route path="stats" element={<AdminDashboardPage />} />
          <Route path="users" element={<AdminUsersPage />} />
          <Route path="products" element={<AdminProductsPage />} />
          <Route path="education" element={<AdminEducationPage />} />
          <Route path="dermatologists" element={<AdminDermatologistsPage />} />
          <Route path="doctor-access" element={<AdminDoctorAccessPage />} />
          <Route path="review-activity" element={<AdminReviewActivityPage />} />
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Route>,
  ),
);
export default function App() {
  return (
    <ErrorBoundary>
      <RouterProvider router={router} />
    </ErrorBoundary>
  );
}
