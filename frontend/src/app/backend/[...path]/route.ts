/**
 * Server-side proxy for everything the console fetches: /backend/* -> the
 * FastAPI service at MARITIME_API_URL. The browser never calls the API
 * directly, which keeps CORS and API-host configuration in one place.
 *
 * This is a route handler rather than a `rewrites()` entry in
 * next.config.mjs on purpose. Rewrite destinations are resolved at *build*
 * time and frozen into .next/routes-manifest.json, so with `output:
 * "standalone"` the container proxied to whatever MARITIME_API_URL was set
 * to in the builder -- the compose service could not point the console at
 * `http://api:8000` at all, and every data call failed with ECONNREFUSED
 * 127.0.0.1:8000 while the page itself loaded fine. Reading the variable
 * per request is what makes one image runnable against any backend.
 */
import { NextResponse, type NextRequest } from "next/server";

// The default matches `maritime-sa serve` on the same host.
const apiUrl = () =>
  (process.env.MARITIME_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

// Never prerender or cache: every one of these is live scene state.
export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/** Hop-by-hop and origin-specific headers that must not be forwarded. */
const STRIP = new Set(["host", "connection", "content-length", "accept-encoding"]);

async function proxy(req: NextRequest, params: { path?: string[] }): Promise<Response> {
  const base = apiUrl();
  // params.path arrives decoded; re-encode so a contact id containing a
  // slash or a space survives the second hop intact.
  const path = (params.path ?? []).map(encodeURIComponent).join("/");
  const target = `${base}/${path}${req.nextUrl.search}`;

  const headers = new Headers();
  req.headers.forEach((v, k) => {
    if (!STRIP.has(k.toLowerCase())) headers.set(k, v);
  });

  // Bodies here are small (the forensic POST carries a query string, not a
  // payload), so buffering avoids the duplex-stream dance entirely.
  const body =
    req.method === "GET" || req.method === "HEAD" ? undefined : await req.arrayBuffer();

  let upstream: Response;
  try {
    upstream = await fetch(target, { method: req.method, headers, body, cache: "no-store" });
  } catch (err) {
    // Say which host could not be reached. A misconfigured MARITIME_API_URL
    // is the failure this proxy exists to make legible, so it must not
    // surface as an anonymous 500.
    const detail = err instanceof Error ? err.message : String(err);
    return NextResponse.json(
      { error: `cannot reach the maritime-sa API at ${base}`, detail },
      { status: 502 },
    );
  }

  const out = new Headers(upstream.headers);
  out.delete("content-encoding");
  out.delete("content-length");
  out.delete("transfer-encoding");
  return new NextResponse(upstream.body, { status: upstream.status, headers: out });
}

export const GET = (req: NextRequest, ctx: { params: { path?: string[] } }) =>
  proxy(req, ctx.params);
export const HEAD = GET;
export const POST = GET;
