import { Link } from "react-router-dom";
import { Logo } from "../Logo";
export function Brand({ className = "" }: { className?: string }) {
  return (
    <Link
      to="/"
      className={`ds-brand ${className}`}
      aria-label="DermaSoul home"
    >
      <Logo size={38} />
      <span className="ds-brand-word">
        DermaSoul<i>.</i>
      </span>
    </Link>
  );
}
