import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { AuthLayout } from "./layout/AuthLayout";

export function AccountAccessCard({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <AuthLayout title={title} eyebrow="Your account" description={description}>
      {children}
      <Link to="/login" className="ds-link mt-6">
        Back to sign in
      </Link>
    </AuthLayout>
  );
}
