import { Outlet } from "react-router-dom";
import { SiteHeader } from "./SiteHeader";
import { SiteFooter } from "./SiteFooter";
export function PublicLayout() {
  return (
    <div className="ds-public relative flex min-h-screen flex-col">
      <a className="ds-skip" href="#main-content">
        Skip to content
      </a>
      <SiteHeader mode="public" />
      <main
        id="main-content"
        tabIndex={-1}
        className="min-w-0 flex-1 outline-none"
      >
        <Outlet />
      </main>
      <SiteFooter />
    </div>
  );
}
