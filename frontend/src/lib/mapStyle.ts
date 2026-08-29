import type { StyleSpecification } from "maplibre-gl";

// --- Basemap selection -----------------------------------------------------
// Resolved at build time from NEXT_PUBLIC_* env (see frontend/.env.example):
//
//   1. NEXT_PUBLIC_CARTO_BASEMAP_STYLE set -> use that style.json URL. If it
//      needs auth, also set NEXT_PUBLIC_CARTO_API_KEY and it is appended as
//      `?api_key=...`. This is the path for a CARTO cloud-native / Workspace
//      vector basemap.
//   2. otherwise -> CARTO's hosted "dark matter" VECTOR style, which serves
//      keyless. A key, if present, is attached to raise rate limits.
//
// Why not the raster tiles: `basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png`
// used to be the keyless default, but CARTO now stamps "API KEY REQUIRED"
// diagonally across every tile returned without one — a 200 response that
// renders as a watermarked map, so it fails silently rather than loudly. The
// vector tiles behind the GL style below are still served keyless and clean.
//
// NOTE: NEXT_PUBLIC_* values are inlined into the browser bundle, so a key is
// visible to anyone loading the page. Domain-restrict it in the CARTO
// dashboard (Developers -> API Keys).

const CARTO_API_KEY = process.env.NEXT_PUBLIC_CARTO_API_KEY?.trim() || "";
const CARTO_BASEMAP_STYLE = process.env.NEXT_PUBLIC_CARTO_BASEMAP_STYLE?.trim() || "";

// CARTO's hosted vector dark style. Works keyless; the key raises rate limits
// and unlocks enterprise styles.
const CARTO_VECTOR_DARK =
  "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";

function withKey(url: string): string {
  if (!CARTO_API_KEY) return url;
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}api_key=${encodeURIComponent(CARTO_API_KEY)}`;
}

// maplibre-gl's Map accepts a style URL string or an inline StyleSpecification.
export const DARK_BASEMAP: string | StyleSpecification = withKey(
  CARTO_BASEMAP_STYLE || CARTO_VECTOR_DARK,
);

// Exported for any future CARTO Maps API / SQL API data calls from the client.
export { CARTO_API_KEY };

// Black Sea basin — used before /scene/geo focus_bbox arrives, then the map
// fits to focus_bbox (the corridors + zones, ~28.6E–41E).
export const INITIAL_VIEW = { longitude: 34.0, latitude: 43.6, zoom: 5.6 };

// The map is clamped to the basin: the console is an AOI console, and panning
// off it only buys empty water and basemap tiles for an area this system holds
// no data for. [[west, south], [east, north]] — the basin (~27.4E–41.8E,
// 40.9N–46.7N) plus a margin so the edge corridors are not pinned to the frame.
export const AOI_BOUNDS: [[number, number], [number, number]] = [
  [26.5, 40.0],
  [42.5, 47.5],
];

// Zooming out past this would show the whole clamp as letterboxing.
export const MIN_ZOOM = 5.0;
export const MAX_ZOOM = 15;

/** Widen the clamp so a contact outside the basin is still reachable. */
export function boundsCovering(
  bbox: number[] | undefined,
): [[number, number], [number, number]] {
  const [[w, s], [e, n]] = AOI_BOUNDS;
  if (!bbox || bbox.length < 4) return AOI_BOUNDS;
  const [bw, bs, be, bn] = bbox;
  return [
    [Math.min(w, bw - 0.5), Math.min(s, bs - 0.5)],
    [Math.max(e, be + 0.5), Math.max(n, bn + 0.5)],
  ];
}
