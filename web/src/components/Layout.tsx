import { Link, NavLink, Outlet } from "react-router";
import { DEFAULT_RESORT } from "../data/resorts";

const NAV = [
  { to: `/resorts/${DEFAULT_RESORT}`, label: "Forecast" },
  { to: "/accuracy", label: "Accuracy" },
  { to: "/api", label: "API" },
  { to: "/about", label: "About" },
  { to: "/support", label: "Support" },
];

// USWDS basic header and slim footer, without the federal banner or identifier (ADR-0012).
export function Layout() {
  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main-content"
        className="sr-only bg-primary px-4 py-2 text-white focus:not-sr-only focus:absolute focus:left-2 focus:top-2"
      >
        Skip to main content
      </a>
      <header className="border-b border-base-lighter">
        <div className="mx-auto flex max-w-6xl flex-wrap items-end justify-between gap-x-8 gap-y-2 px-4 pt-6 pb-0 md:pb-4">
          <Link to="/" className="pb-2 text-2xl font-bold text-ink no-underline hover:text-ink">
            closedsnow
          </Link>
          <nav aria-label="Primary" className="w-full md:w-auto">
            <ul className="flex flex-wrap gap-x-6">
              {NAV.map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    className={({ isActive }) =>
                      `-mb-px block border-b-4 py-2 font-bold no-underline md:mb-[-1.0625rem] md:pb-4 ${
                        isActive
                          ? "border-primary text-primary"
                          : "border-transparent text-base-darker hover:border-primary hover:text-primary"
                      }`
                    }
                  >
                    {item.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
        </div>
      </header>
      <main id="main-content" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8">
        <Outlet />
      </main>
      <footer className="bg-base-lightest">
        <div className="mx-auto flex max-w-6xl flex-wrap justify-between gap-4 px-4 py-6 text-sm text-base-dark">
          <p>closedsnow is free and open. Not affiliated with the National Weather Service or Massanutten Resort.</p>
          <p>
            <Link to="/support">Support the project</Link>
          </p>
        </div>
      </footer>
    </div>
  );
}
