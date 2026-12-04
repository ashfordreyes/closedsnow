import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import Home from "./Home";
import Login from "./Login";

// No router yet: two pages, plain links, the dev server and host fall back to index.html.
const Page = window.location.pathname.startsWith("/login") ? Login : Home;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Page />
  </StrictMode>,
);
