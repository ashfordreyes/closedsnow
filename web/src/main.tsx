import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { skipLogin } from "./auth";

// No router: three pages, plain links, and the dev server and host fall back to index.html.
// Pages are lazy so MapLibre loads only on the dashboard and Firebase only where a user is needed.
const Dashboard = lazy(() => import("./Dashboard"));
const Home = lazy(() => import("./Home"));
const Login = lazy(() => import("./Login"));

function DevLogin() {
  return (
    <main className="grid min-h-screen place-items-center px-4">
      <p className="max-w-sm rounded-sm border border-storm-border bg-storm-panel p-8 text-center shadow-panel">
        Login is skipped in this dev build (<code>VITE_SKIP_LOGIN</code>). <a className="font-semibold text-storm-primary underline" href="/">Open the dashboard</a>.
      </p>
    </main>
  );
}

const path = window.location.pathname.replace(/\/+$/, "") || "/";
// Every unknown path (including the old /map) shows the dashboard.
const Page = path === "/about" ? Home
  : path === "/login" ? (skipLogin ? DevLogin : Login)
  : Dashboard;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Suspense fallback={null}>
      <Page />
    </Suspense>
  </StrictMode>,
);
