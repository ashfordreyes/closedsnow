import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import Home from "./Home";
import Login from "./Login";
import Chat from "./Chat";

// No router yet: three pages, plain links, the dev server and host fall back to index.html.
const path = window.location.pathname;
const Page = path.startsWith("/login") ? Login : path.startsWith("/chat") ? Chat : Home;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Page />
  </StrictMode>,
);
