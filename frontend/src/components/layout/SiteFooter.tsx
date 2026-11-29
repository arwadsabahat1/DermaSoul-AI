import { Link } from "react-router-dom";
import { useAuth } from "../../contexts/AuthContext";
import { Brand } from "../ui/Brand";
export function SiteFooter() {
  const { user } = useAuth();
  return (
    <footer className="ds-footer">
      <div className="ds-footer-inner">
        <div>
          <Brand />
          <p>
            A clearer starting point for your skin. AI-assisted insights, useful
            education, and a way to connect your assessment with professional
            care.
          </p>
        </div>
        <nav aria-label="Footer navigation">
          <Link
            to={user ? "/app/analyze" : "/login"}
            state={{ from: "/app/analyze" }}
          >
            Skin analysis
          </Link>
          <Link to="/conditions">Skin library</Link>
          <Link to="/about">About</Link>
          <Link to={user ? "/app/profile" : "/login"}>Your account</Link>
        </nav>
      </div>
      <div className="ds-footer-bottom">
        <span>
          AI guidance supports care. It does not replace a medical diagnosis.
        </span>
        <span>DermaSoul · A little clarity, every day.</span>
      </div>
    </footer>
  );
}
