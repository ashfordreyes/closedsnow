import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import Home from "./Home";

const skipLogin = import.meta.env.DEV && import.meta.env.VITE_SKIP_LOGIN === "true";
const Login = lazy(() => import("./Login"));
const Chat = lazy(() => import("./Chat"));

// No router yet: three pages, plain links, the dev server and host fall back to index.html.
const path = window.location.pathname;
const Page = !skipLogin && path.startsWith("/login") ? Login : path.startsWith("/chat") ? Chat : Home;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Suspense fallback={null}>
      <Page />
    </Suspense>
  </StrictMode>,
);
