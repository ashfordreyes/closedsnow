import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { skipLogin } from "./auth";

// No router: four pages, plain links, and the dev server and host fall back to index.html.
// Pages are lazy so MapLibre loads only on /map and Firebase only where a user is needed.
const Chat = lazy(() => import("./Chat"));
const Home = lazy(() => import("./Home"));
const Login = lazy(() => import("./Login"));
const StormWatch = lazy(() => import("./map/StormWatch"));

function DevLogin() {
  return (
    <main className="grid min-h-screen place-items-center bg-frost px-4">
      <p className="max-w-sm rounded-lg bg-white p-8 text-center shadow-sm">
        Login is skipped in this dev build (<code>VITE_SKIP_LOGIN</code>). <a className="font-semibold text-glacier-dark underline" href="/">Open the chat</a>.
      </p>
    </main>
  );
}

const path = window.location.pathname.replace(/\/+$/, "") || "/";
// Every unknown path shows Chat.
const Page = path === "/about" ? Home
  : path === "/login" ? (skipLogin ? DevLogin : Login)
  : path === "/map" ? StormWatch
  : Chat;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Suspense fallback={null}>
      <Page />
    </Suspense>
  </StrictMode>,
);
