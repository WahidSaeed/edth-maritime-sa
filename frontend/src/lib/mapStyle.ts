import type { StyleSpecification } from "maplibre-gl";

// --- Basemap selection -----------------------------------------------------
// Resolved at build time from NEXT_PUBLIC_* env (see frontend/.env.example),
// in priority order:
//
//   1. NEXT_PUBLIC_CARTO_BASEMAP_STYLE set  -> use that style.json URL. If it
//      needs auth, also set NEXT_PUBLIC_CARTO_API_KEY and it is appended as
//      `?api_key=...`. This is the path for a CARTO cloud-native / Workspace
//      vector basemap.
//   2. only NEXT_PUBLIC_CARTO_API_KEY set   -> CARTO's hosted "dark matter"
//      vector style, with the key attached.
//   3. neither                              -> the original free, keyless
//      CARTO dark raster tiles (fine for a demo).
//
// NOTE: NEXT_PUBLIC_* values are inlined into the browser bundle, so the key
// is visible to anyone loading the page. Domain-restrict it in the CARTO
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

// Keyless raster fallback — unchanged demo default.
const DARK_RASTER: StyleSpecification = {
  version: 8,
  sources: {
    carto: {
      type: "raster",
      tiles: [
        "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
        "https://b.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
        "https://c.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
      ],
      tileSize: 256,
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
    },
  },
  layers: [
    { id: "bg", type: "background", paint: { "background-color": "#0b0f14" } },
    { id: "carto", type: "raster", source: "carto", paint: { "raster-opacity": 0.85 } },
  ],
};

// maplibre-gl's Map accepts a style URL string or an inline StyleSpecification.
export const DARK_BASEMAP: string | StyleSpecification = CARTO_BASEMAP_STYLE
  ? withKey(CARTO_BASEMAP_STYLE)
  : CARTO_API_KEY
    ? withKey(CARTO_VECTOR_DARK)
    : DARK_RASTER;

// Exported for any future CARTO Maps API / SQL API data calls from the client.
export { CARTO_API_KEY };

// Black Sea basin — used before /scene/geo focus_bbox arrives, then the map
// fits to focus_bbox (the corridors + zones, ~28.6E–41E).
export const INITIAL_VIEW = { longitude: 34.0, latitude: 43.6, zoom: 5.6 };
