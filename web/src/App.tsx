import { createBrowserRouter, Navigate, RouterProvider } from "react-router";
import { Layout } from "./components/Layout";
import { ResortPage } from "./pages/ResortPage";
import { AccuracyPage } from "./pages/AccuracyPage";
import { ApiDocsPage } from "./pages/ApiDocsPage";
import { SupportPage } from "./pages/SupportPage";
import { AboutPage } from "./pages/AboutPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { DEFAULT_RESORT } from "./data/resorts";

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { index: true, element: <Navigate to={`/resorts/${DEFAULT_RESORT}`} replace /> },
      { path: "resorts/:slug", element: <ResortPage /> },
      { path: "accuracy", element: <AccuracyPage /> },
      { path: "api", element: <ApiDocsPage /> },
      { path: "support", element: <SupportPage /> },
      { path: "about", element: <AboutPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
