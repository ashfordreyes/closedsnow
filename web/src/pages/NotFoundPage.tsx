import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <div className="max-w-prose space-y-4">
      <h1 className="text-4xl">Page not found</h1>
      <p>We couldn't find that page.</p>
      <p>
        <Link to="/">Go to the forecast</Link>
      </p>
    </div>
  );
}
