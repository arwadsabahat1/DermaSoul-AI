import type { ReactNode } from "react";
import { RevealText } from "./RevealText";
type PageHeaderProps = {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
  className?: string;
};
export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  className = "",
}: PageHeaderProps) {
  return (
    <header
      className={`ds-page-header flex flex-wrap items-end justify-between gap-5 ${className}`}
    >
      <div className="min-w-0">
        {eyebrow ? <p className="ds-eyebrow">{eyebrow}</p> : null}
        <h1 className="mt-3"><RevealText>{title}</RevealText></h1>
        {description ? (
          <p className="ds-muted mt-4 max-w-3xl text-base">{description}</p>
        ) : null}
      </div>
      {actions ? (
        <div className="flex flex-wrap items-center gap-3">{actions}</div>
      ) : null}
    </header>
  );
}
