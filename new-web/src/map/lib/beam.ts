/** Beam geometry shared by the hover tooltip and the 3D mesh builder, so the two can
 *  never disagree about where a return sits in space.
 *
 *  Both use the standard 4/3 effective-earth refraction model: radio waves bend toward
 *  the earth slightly less than the earth curves away beneath them, and treating the
 *  earth as (4/3) times its true radius reproduces that bend with straight-line geometry.
 */
export const EFFECTIVE_EARTH_RADIUS_M = (4 / 3) * 6_371_000;

/** Beam-centre height above the radar, for a ground distance under the standard 4/3
 *  effective-earth refraction model. The s²/(2·ae) term is the earth curving away beneath
 *  the beam; without it a 0.5° cut reads 1.75 km at 200 km instead of the true ~4.1 km.
 *  Accurate to well under 1% inside 250 km — the cheap closed form for per-frame hover.
 */
export function beamHeightM(groundRangeM: number, elevationDeg: number): number {
  const elevationRad = (elevationDeg * Math.PI) / 180;
  return groundRangeM * Math.tan(elevationRad) + (groundRangeM * groundRangeM) / (2 * EFFECTIVE_EARTH_RADIUS_M);
}

/** Exact forward model, for placing 3D mesh vertices from slant range: the beam-height
 *  formula inverted back into height and ground range from a gate's true along-beam
 *  distance, rather than approximated from ground range as `beamHeightM` is. */
export function beamPoint(slantRangeM: number, elevationDeg: number): { heightM: number; groundRangeM: number } {
  const elevationRad = (elevationDeg * Math.PI) / 180;
  const ae = EFFECTIVE_EARTH_RADIUS_M;
  const heightM = Math.sqrt(slantRangeM * slantRangeM + ae * ae + 2 * slantRangeM * ae * Math.sin(elevationRad)) - ae;
  const groundRangeM = ae * Math.asin((slantRangeM * Math.cos(elevationRad)) / (ae + heightM));
  return { heightM, groundRangeM };
}

/** Great-circle distance and bearing from the station to a point, via the haversine
 *  formula on a spherical earth — accurate to well under 0.5% at radar-scan distances,
 *  which is what a per-frame hover tooltip and the 3D ground reference need. */
export function groundRangeAndBearing(stationLat: number, stationLon: number, lat: number, lon: number): { rangeM: number; bearingDeg: number } {
  const earthRadiusM = 6_371_000;
  const stationLatRad = (stationLat * Math.PI) / 180;
  const latRad = (lat * Math.PI) / 180;
  const deltaLatRad = ((lat - stationLat) * Math.PI) / 180;
  const deltaLonRad = ((lon - stationLon) * Math.PI) / 180;

  const a = Math.sin(deltaLatRad / 2) ** 2 + Math.cos(stationLatRad) * Math.cos(latRad) * Math.sin(deltaLonRad / 2) ** 2;
  const rangeM = earthRadiusM * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));

  const y = Math.sin(deltaLonRad) * Math.cos(latRad);
  const x = Math.cos(stationLatRad) * Math.sin(latRad) - Math.sin(stationLatRad) * Math.cos(latRad) * Math.cos(deltaLonRad);
  const bearingDeg = ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;

  return { rangeM, bearingDeg };
}

/** The inverse of `groundRangeAndBearing`: where you land starting from the station and
 *  travelling `rangeM` along `bearingDeg`. Same spherical-earth model, so the 2D range
 *  rings and the 3D ground reference cannot disagree about where 100 km is. */
export function destinationPoint(stationLat: number, stationLon: number, rangeM: number, bearingDeg: number): { lat: number; lon: number } {
  const earthRadiusM = 6_371_000;
  const angular = rangeM / earthRadiusM;
  const bearingRad = (bearingDeg * Math.PI) / 180;
  const latRad = (stationLat * Math.PI) / 180;
  const lonRad = (stationLon * Math.PI) / 180;

  const destLatRad = Math.asin(Math.sin(latRad) * Math.cos(angular) + Math.cos(latRad) * Math.sin(angular) * Math.cos(bearingRad));
  const destLonRad = lonRad + Math.atan2(Math.sin(bearingRad) * Math.sin(angular) * Math.cos(latRad), Math.cos(angular) - Math.sin(latRad) * Math.sin(destLatRad));

  return { lat: (destLatRad * 180) / Math.PI, lon: (((destLonRad * 180) / Math.PI + 540) % 360) - 180 };
}
