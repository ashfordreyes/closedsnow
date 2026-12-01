import Masthead from "../../components/Masthead";
import SiteFooter from "../../components/SiteFooter";

export const metadata = {
  title: "Terms of service",
  description: "Terms governing use of Tropopoint, an independent NEXRAD Level II radar display not intended for life-safety decisions.",
};

export default function TermsPage() {
  return (
    <main className="radar-console notes-console">
      <Masthead active={null} />
      <article className="notes-article" id="main-content" tabIndex={-1}>
        <div className="panel-kicker">Legal</div>
        <h1>Terms of service</h1>
        <p className="notes-updated">Last updated: August 19, 2026</p>

        <p>
          These terms govern your use of Tropopoint, an independent radar-visualization
          service currently offered as a private beta. By creating an account or using
          the service, you agree to these terms.
        </p>

        <h2>The service</h2>
        <p>
          Tropopoint renders publicly available NOAA NEXRAD Level II radar volumes into
          interactive map tiles and a 3D visualization. Tropopoint is an independent
          project and is not affiliated with, endorsed by, or operated on behalf of
          NOAA, the National Weather Service, or any government agency.
        </p>

        <h2>Not for life-safety use</h2>
        <p>
          Tropopoint is provided for informational and visualization purposes only. It
          is <strong>not</strong> a substitute for official weather warnings, watches,
          or forecasts issued by the National Weather Service or other authoritative
          sources. Do not rely on Tropopoint to make decisions about severe weather,
          aviation, marine, or any other situation involving risk to life, health, or
          property. Always consult official sources for time-critical or safety-critical
          decisions.
        </p>

        <h2>Private beta and accounts</h2>
        <p>
          Access is currently invite-only and requires approval before an account can
          sign in. We may revoke, suspend, or decline to grant access at any time and
          for any reason, including during the beta period. You are responsible for
          keeping your credentials confidential and for all activity under your
          account.
        </p>

        <h2>Acceptable use</h2>
        <p>You agree not to:</p>
        <ul className="notes-list">
                    <li>Probe, scan, or overload the service&rsquo;s API or infrastructure.</li>
          <li>Scrape, resell, or redistribute rendered tiles or volume data at scale without permission.</li>
          <li>Use the service for any unlawful purpose or in a way that infringes the rights of others.</li>
        </ul>

        <h2>Data sources and attribution</h2>
        <p>
          Radar data is sourced from NOAA&rsquo;s public NEXRAD Level II archive.
          Basemap and satellite imagery are provided by third-party tile services
          (Esri ArcGIS Online, MapLibre, and NASA GIBS) and remain subject to those
          providers&rsquo; own terms. Tropopoint displays required attribution for
          each source in the map interface.
        </p>

        <h2>Availability</h2>
        <p>
          Tropopoint is provided on an &ldquo;as is&rdquo; and &ldquo;as
          available&rdquo; basis, without warranties of any kind, express or implied,
          including any warranty of accuracy, merchantability, fitness for a particular
          purpose, or non-infringement. We do not guarantee uninterrupted access,
          particular refresh cadence, or that any radar volume will be free of gaps,
          delays, or artifacts introduced upstream by the originating station or NOAA
          archive.
        </p>

        <h2>Limitation of liability</h2>
        <p>
          To the maximum extent permitted by law, Tropopoint and its operator will not
          be liable for any indirect, incidental, special, consequential, or punitive
          damages, or any loss of data, revenue, or goodwill, arising from your use of
          or inability to use the service, even if advised of the possibility of such
          damages.
        </p>

        <h2>Changes to the service or these terms</h2>
        <p>
          Because Tropopoint is in active development, features, endpoints, and access
          may change or be discontinued at any time without notice. We may update
          these terms as the service evolves; the date at the top of this page
          reflects the latest revision. Continued use after a change constitutes
          acceptance of the revised terms.
        </p>

        <h2>Termination</h2>
        <p>
          We may suspend or terminate your access at any time, with or without cause.
          You may stop using the service and request account deletion at any time by
          contacting us.
        </p>

        <h2>Contact</h2>
        <p>
          Questions about these terms can be sent to{" "}
          <a href="mailto:you@example.com">you@example.com</a>.
        </p>

        <SiteFooter />
      </article>
    </main>
  );
}
