import type { ButtonHTMLAttributes, ReactNode } from "react";
type Variant = "primary" | "secondary" | "ghost" | "danger";
export function Button({
  children,
  variant = "primary",
  loading,
  className = "",
  type = "button",
  disabled,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  children: ReactNode;
  variant?: Variant;
  loading?: boolean;
}) {
  return (
    <button
      type={type}
      disabled={Boolean(loading || disabled)}
      aria-busy={loading || undefined}
      className={`ds-button ${variant === "primary" ? "" : `ds-button--${variant}`} ${className}`}
      {...props}
    >
      {loading ? (
        <>
          <span
            aria-hidden
            className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent opacity-70"
          />
          Working…
        </>
      ) : (
        children
      )}
    </button>
  );
}
