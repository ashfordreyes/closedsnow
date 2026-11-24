import { Link } from "react-router";

export function AboutPage() {
  return (
    <div className="max-w-prose space-y-6">
      <h1 className="text-4xl">About closedsnow</h1>
      <p className="text-lg">
        closedsnow forecasts when it will be cold and dry enough to make snow, mountain by mountain, from the resort's own
        weather station.
      </p>
      <h2 className="text-2xl">Free and open</h2>
      <p>
        The forecasts are free, and so is the <Link to="/api">API</Link>. If closedsnow is useful to you,{" "}
        <Link to="/support">pay what you want</Link>, including nothing.
      </p>
      <h2 className="text-2xl">What's next</h2>
      <ul className="list-disc space-y-2 pl-6">
        <li>Massanutten first, more mountains after that.</li>
        <li>Longer forecasts, up to 48 hours.</li>
        <li>Webcam-based detection of when the snow guns are actually running.</li>
      </ul>
    </div>
  );
}
