import Masthead from "../../components/Masthead";
import SiteFooter from "../../components/SiteFooter";

export const metadata = {
  title: "Technical notes",
  description: "Level II sourcing, beam-height model, split-cut handling, product definitions and refresh cadence used by Tropopoint.",
};

export default function DataNotesPage() {
  return (
    <main className="radar-console notes-console">
      <Masthead active="notes" />
      <article className="notes-article" id="main-content" tabIndex={-1}>
        <div className="panel-kicker">Technical notes</div>
        <h1>Level II processing</h1>

        <h2>Level II sourcing</h2>
        <p>
          Tropopoint reads NEXRAD Level II data directly from the NOAA archive on AWS
          (<code>unidata-nexrad-level2</code>), the same open bucket the National Weather
          Service publishes to in near real time. Each station uploads finished volumes as
          soon as they complete a full scan; Tropopoint looks up the newest file for a
          station&rsquo;s current UTC day, falling back to the previous day around midnight
          UTC, and decodes it directly rather than relying on a pre-rendered product.
        </p>

        <h2>The beam model</h2>
        <p>
          A radar beam does not travel in a straight line relative to the ground: standard
          atmospheric refraction bends it very slightly toward the earth, less than the
          earth curves away beneath it. Tropopoint models this with the standard
          &ldquo;4/3 effective earth&rdquo; approximation &mdash; treating the earth as
          4/3 its true radius and the beam as a straight line above it. This is why a
          0.5&deg; elevation cut reads roughly 4&nbsp;km above ground at 200&nbsp;km range,
          not the 1.75&nbsp;km a naive flat-earth trigonometry would suggest: the
          earth-curvature term grows with the square of ground range and dominates at
          longer distances. The hover tooltip and the 3D scene share one implementation of
          this model, so the two can never disagree about where a return actually sits.
        </p>

        <h2>Split cuts</h2>
        <p>
          Many WSR-88D volume coverage patterns scan the same low elevation angle twice: a
          long-range &ldquo;surveillance&rdquo; sweep that measures reflectivity out to the
          radar&rsquo;s full range, and a shorter &ldquo;Doppler&rdquo; sweep at the
          identical elevation that adds velocity and spectrum width. Because both sweeps
          share an elevation angle, the angle alone cannot identify which is which &mdash;
          Tropopoint labels each by its scan mode instead, and when you switch to a
          velocity or spectrum-width product it hops to the Doppler twin of whatever
          elevation you were viewing.
        </p>

        <h2>Product definitions</h2>
        <dl className="notes-definitions">
          <div><dt>Reflectivity (REF) · dBZ</dt><dd>Returned power, a proxy for precipitation intensity. Logarithmic: every 10 dB is a tenfold increase in reflected energy.</dd></div>
          <div><dt>Velocity (VEL) · m/s</dt><dd>Motion directly toward or away from the radar, from the Doppler shift of the returned pulse. Positive is outbound, negative inbound &mdash; motion across the beam is invisible to a single radar.</dd></div>
          <div><dt>Spectrum width (SW) · m/s</dt><dd>The spread of velocities within one radar gate. High values mark turbulence, wind shear, or a mix of different targets in the same volume.</dd></div>
          <div><dt>Differential reflectivity (ZDR) · dB</dt><dd>The ratio of horizontally to vertically polarized returned power. Distinguishes flat, wide raindrops (high values) from vertically stretched hail or spherical targets (values near zero).</dd></div>
          <div><dt>Correlation coefficient (CC) · ρhv</dt><dd>How similarly two orthogonal polarizations behave pulse to pulse. Near 1.0 for uniform meteorological targets; low values flag mixed-phase precipitation, ground clutter, or biological scatterers.</dd></div>
        </dl>

        <h2>Refresh cadence</h2>
        <p>
          Volume scan strategies typically complete every 4&ndash;10 minutes depending on
          the active pattern. Tropopoint polls for a newer volume every 60 seconds and
          reloads automatically when one appears, so the console is never more than a
          minute behind whatever the station has actually published.
        </p>
        <SiteFooter />
      </article>
    </main>
  );
}
