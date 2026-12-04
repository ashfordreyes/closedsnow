import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import Home from "./Home";

const skipLogin = import.meta.env.DEV && import.meta.env.VITE_SKIP_LOGIN === "true";
const Login = lazy(() => import("./Login"));

// No router yet: two pages, plain links, the dev server and host fall back to index.html.
const Page = !skipLogin && window.location.pathname.startsWith("/login") ? Login : Home;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Suspense fallback={null}>
      <Page />
    </Suspense>
  </StrictMode>,
);
