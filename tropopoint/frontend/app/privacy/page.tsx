import Masthead from "../../components/Masthead";
import SiteFooter from "../../components/SiteFooter";

export const metadata = {
  title: "Privacy policy",
  description: "How Tropopoint handles data: no accounts, no cookies, no analytics; display preferences stay in browser storage.",
};

export default function PrivacyPage() {
  return (
    <main className="radar-console notes-console">
      <Masthead active={null} />
      <article className="notes-article" id="main-content" tabIndex={-1}>
        <div className="panel-kicker">Legal</div>
        <h1>Privacy policy</h1>
        <p className="notes-updated">Last updated: August 19, 2026</p>

        <p>
          Tropopoint is an independent radar-visualization service. This page describes
          the information the service collects, how it is used, and who it is shared
          with. It applies to the Tropopoint web app and its API.
        </p>

        <h2>Information you provide</h2>
        <p>
          Tropopoint has no accounts and no sign-in. It asks for no email address,
          password, name, phone number, or billing details, and there is nothing
          for you to submit to it.
        </p>

        <h2>Cookies</h2>
        <p>
          Tropopoint sets no cookies at all &mdash; no session, analytics, or
          advertising cookies &mdash; so there is no consent banner.
        </p>

        <h2>Local storage</h2>
        <p>
          Tropopoint saves your display preferences &mdash; whether you view distances
          and altitudes in metric or imperial units, and whether the app runs in
          simple or advanced mode &mdash; in your browser&rsquo;s local storage.
          These values stay on your device, are not sent to any server, and identify
          nothing about you.
        </p>

        <h2>What we don&rsquo;t collect</h2>
        <p>
          Tropopoint has no analytics, advertising, or tracking scripts of any kind, no
          browser geolocation, and no contact or feedback forms that would collect your
          name or message. The service has no database of user records because it has
          no user accounts.
        </p>

        <h2>Radar and map data</h2>
        <p>
          The weather imagery you view comes from NOAA&rsquo;s public NEXRAD Level II
          archive on AWS and is not personal data. Loading the map also requests
          basemap and satellite tiles from third-party tile providers (currently Esri
          ArcGIS Online, the MapLibre demo style, and NASA&rsquo;s Global Imagery
          Browse Services for the optional satellite overlay). As with any web
          request, these providers receive your IP address and standard browser
          request headers when your browser fetches their tiles directly &mdash;
          Tropopoint does not proxy or log this traffic.
        </p>

        <h2>Who we share data with</h2>
        <p>
          We don&rsquo;t sell or rent your information. Tropopoint is a desktop
          application that runs its radar processing on your own computer, so the
          only other parties involved are the map tile providers listed above and
          the public weather data sources, which receive requests directly from
          your computer.
        </p>

        <h2>Data retention</h2>
        <p>
          Tropopoint retains nothing about you: there are no account records and no
          server-side record of your use of the app. Downloaded radar imagery is cached
          in your operating system&rsquo;s per-user cache folder and can be deleted at any time.
        </p>

        <h2>Your choices</h2>
        <p>
          Uninstalling the app and deleting its cache folder removes the only data
          Tropopoint keeps. To ask any question about this policy, contact us at{" "}
          <a href="mailto:you@example.com">you@example.com</a>.
        </p>

        <h2>Changes to this policy</h2>
        <p>
          If this policy changes materially, we will update the date at the top of
          this page. Continued use of Tropopoint after a change constitutes acceptance
          of the revised policy.
        </p>

        <h2>Contact</h2>
        <p>
          Questions about this policy or your data can be sent to{" "}
          <a href="mailto:you@example.com">you@example.com</a>.
        </p>

        <SiteFooter />
      </article>
    </main>
  );
}
