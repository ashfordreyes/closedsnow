const backendUrl = process.env.RADAR_API_URL;
const apiSecret = process.env.RADAR_API_SECRET;

export async function GET(request: Request, context: { params: Promise<{ path: string[] }> }) {
  if (!backendUrl || !apiSecret) {
    return Response.json({ error: "Radar backend is not configured" }, { status: 503 });
  }

  const { path } = await context.params;
  const incomingUrl = new URL(request.url);
  const target = new URL(path.map(encodeURIComponent).join("/"), `${backendUrl.replace(/\/$/, "")}/`);
  target.search = incomingUrl.search;

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      headers: { "x-radar-api-secret": apiSecret },
      // Deliberately not Next's data cache: the backend secret lives only on this side of
      // the proxy, and radar renders go stale on their own schedule.
      cache: "no-store",
      // An abandoned station switch should stop costing a backend render the moment the
      // browser gives up on it.
      signal: request.signal,
    });
  } catch {
    if (request.signal.aborted) return new Response(null, { status: 499 });
    // Callers parse failures as JSON; an unhandled throw here would hand them Next's
    // HTML error page instead.
    return Response.json({ error: "Radar backend is unavailable. Please try again." }, { status: 502 });
  }

  const headers = new Headers();
  for (const name of ["content-type"]) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  headers.set("cache-control", "private, no-store");
  return new Response(upstream.body, { status: upstream.status, headers });
}
