// Plan-view ship icons, drawn to canvas and registered as MapLibre images.
//
// Three orthogonal encodings, so an operator can read a contact without a
// click: the *silhouette* is what kind of hull it claims to be, the *size* is
// how long it is, and the *colour* is the queue verdict. Only the last of
// those is the system's judgement — shape and size come from the vessel's own
// AIS message 5, which an impostor writes itself. That is why a stolen
// identity still draws as the hull it claims to be, and the mismatch shows up
// in the ledger rather than on the map.
//
// Icons are drawn bow-up and rotated by COG at render time.

import type { Map as MlMap } from "maplibre-gl";
import { STATUS_COLOR } from "./layers";

export type VesselClass =
  | "cargo"
  | "tanker"
  | "passenger"
  | "fishing"
  | "tug"
  | "high_speed"
  | "special"
  | "pleasure"
  | "other"
  | "unknown";

// Nominal drawing dimensions in icon pixels (not metres — real length is
// applied by icon-size). Proportions are what makes a class recognisable at a
// glance: a tanker is long and full-bodied, a trawler is short and beamy, a
// fast craft is a needle.
const HULL: Record<VesselClass, { len: number; beam: number; bow: number; stern: number }> = {
  cargo: { len: 54, beam: 17, bow: 0.3, stern: 0.06 },
  tanker: { len: 58, beam: 20, bow: 0.22, stern: 0.05 },
  passenger: { len: 46, beam: 15, bow: 0.34, stern: 0.1 },
  fishing: { len: 26, beam: 11, bow: 0.32, stern: 0.12 },
  tug: { len: 22, beam: 11, bow: 0.3, stern: 0.16 },
  high_speed: { len: 46, beam: 10, bow: 0.46, stern: 0.05 },
  special: { len: 38, beam: 13, bow: 0.34, stern: 0.1 },
  pleasure: { len: 24, beam: 7, bow: 0.42, stern: 0.22 },
  other: { len: 38, beam: 14, bow: 0.32, stern: 0.08 },
  unknown: { len: 26, beam: 26, bow: 0, stern: 0 }, // drawn as a diamond instead
};

export const VESSEL_CLASSES = Object.keys(HULL) as VesselClass[];

const CANVAS = 72; // icon box, CSS px (backing store is 2x)
const RATIO = 2;
const OUTLINE = "#0b0f14"; // basemap ground, for separation
const DECK = "rgba(255,255,255,0.62)";

/** Trace a plan-view hull: pointed bow, parallel midbody, squared stern. */
function hullPath(ctx: CanvasRenderingContext2D, c: VesselClass) {
  const { len, beam, bow, stern } = HULL[c];
  const halfB = beam / 2;
  const noseY = -len / 2;
  const shoulderY = noseY + len * bow; // where the bow reaches full beam
  const sternY = len / 2;
  const tuckY = sternY - len * stern; // slight taper into the transom
  const tuckX = halfB * 0.82;

  ctx.beginPath();
  ctx.moveTo(0, noseY);
  // starboard bow: a curve, not a straight line — that reads as a ship
  ctx.quadraticCurveTo(halfB * 0.92, noseY + len * bow * 0.42, halfB, shoulderY);
  ctx.lineTo(halfB, tuckY);
  ctx.lineTo(tuckX, sternY);
  ctx.lineTo(-tuckX, sternY);
  ctx.lineTo(-halfB, tuckY);
  ctx.lineTo(-halfB, shoulderY);
  ctx.quadraticCurveTo(-halfB * 0.92, noseY + len * bow * 0.42, 0, noseY);
  ctx.closePath();
}

/** Class-specific deck furniture, drawn over the hull. */
function deckDetail(ctx: CanvasRenderingContext2D, c: VesselClass) {
  const { len, beam } = HULL[c];
  const halfB = beam / 2;
  ctx.fillStyle = DECK;

  const block = (yCentre: number, h: number, w: number) =>
    ctx.fillRect(-w / 2, yCentre - h / 2, w, h);

  switch (c) {
    case "cargo": {
      // hatch covers forward, accommodation block aft
      for (let i = 0; i < 3; i++) block(-len * 0.24 + i * len * 0.16, len * 0.1, beam * 0.62);
      block(len * 0.3, len * 0.13, beam * 0.78);
      break;
    }
    case "tanker": {
      // continuous deck pipe on the centreline, accommodation right aft
      ctx.fillRect(-beam * 0.05, -len * 0.3, beam * 0.1, len * 0.55);
      block(len * 0.32, len * 0.12, beam * 0.8);
      break;
    }
    case "passenger": {
      // superstructure over most of the length — the giveaway from above
      ctx.beginPath();
      ctx.moveTo(-halfB * 0.62, -len * 0.24);
      ctx.lineTo(halfB * 0.62, -len * 0.24);
      ctx.lineTo(halfB * 0.72, len * 0.3);
      ctx.lineTo(-halfB * 0.72, len * 0.3);
      ctx.closePath();
      ctx.fill();
      break;
    }
    case "fishing": {
      // wheelhouse forward, open working deck aft
      block(-len * 0.14, len * 0.2, beam * 0.66);
      break;
    }
    case "tug": {
      block(-len * 0.08, len * 0.3, beam * 0.7);
      break;
    }
    case "high_speed": {
      ctx.fillRect(-halfB * 0.34, -len * 0.1, halfB * 0.68, len * 0.34);
      break;
    }
    case "special": {
      block(0, len * 0.24, beam * 0.66);
      break;
    }
    case "pleasure":
      break; // too small for detail to survive
    default: {
      block(len * 0.18, len * 0.16, beam * 0.6);
      break;
    }
  }
}

/**
 * A contact whose type we never learned: a hollow diamond, deliberately not
 * ship-shaped. EO- and radar-only contacts land here, and "unassociated,
 * type unknown" is the single most important thing about them.
 */
function diamond(ctx: CanvasRenderingContext2D, color: string) {
  const r = 11;
  ctx.beginPath();
  ctx.moveTo(0, -r);
  ctx.lineTo(r, 0);
  ctx.lineTo(0, r);
  ctx.lineTo(-r, 0);
  ctx.closePath();
  ctx.fillStyle = "rgba(0,0,0,0.55)";
  ctx.fill();
  ctx.lineWidth = 2.6;
  ctx.strokeStyle = OUTLINE;
  ctx.stroke();
  ctx.lineWidth = 1.6;
  ctx.strokeStyle = color;
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(0, 0, 2.1, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
}

function drawIcon(c: VesselClass, color: string): ImageData | null {
  const canvas = document.createElement("canvas");
  canvas.width = CANVAS * RATIO;
  canvas.height = CANVAS * RATIO;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  ctx.scale(RATIO, RATIO);
  ctx.translate(CANVAS / 2, CANVAS / 2);
  ctx.lineJoin = "round";

  if (c === "unknown") {
    diamond(ctx, color);
  } else {
    hullPath(ctx, c);
    // dark outline first, so hulls stay separable where they overlap
    ctx.lineWidth = 3;
    ctx.strokeStyle = OUTLINE;
    ctx.stroke();
    ctx.fillStyle = color;
    ctx.fill();

    // clip the deck furniture to the hull so nothing spills over the side
    ctx.save();
    ctx.clip();
    deckDetail(ctx, c);
    ctx.restore();

    ctx.lineWidth = 0.9;
    ctx.strokeStyle = "rgba(255,255,255,0.5)";
    ctx.stroke();
  }
  return ctx.getImageData(0, 0, canvas.width, canvas.height);
}

export function iconId(c: VesselClass, colorKey: string): string {
  return `ship-${c}-${colorKey}`;
}

// ---------------------------------------------------------------------------
// APP-6D affiliation frames (alternate symbology, toggled on from the map)
// ---------------------------------------------------------------------------
//
// Sea-surface dimension frames: NEUTRAL is a square, every other identity is a
// quatrefoil. PENDING and SUSPECT ("assumed" identities) are dashed. Colours
// are the APP-6D light fill / medium stroke pairs -- the same constants the
// server uses in maritime_sa/app6.py, so the map and the evidence card agree.

export type App6Identity = "pending" | "unknown" | "neutral" | "suspect";
export const APP6_IDENTITIES: App6Identity[] = ["pending", "unknown", "neutral", "suspect"];

const APP6_FILL: Record<App6Identity, string> = {
  pending: "#FFFF80",
  unknown: "#FFFF80",
  neutral: "#AAFFAA",
  suspect: "#FF8080",
};
const APP6_STROKE: Record<App6Identity, string> = {
  pending: "#FFD800",
  unknown: "#FFD800",
  neutral: "#00A651",
  suspect: "#FF0000",
};
const APP6_DASHED: Set<App6Identity> = new Set(["pending", "suspect"]);

export function app6IconId(identity: App6Identity): string {
  return `app6-${identity}`;
}

function drawApp6(identity: App6Identity): ImageData | null {
  const canvas = document.createElement("canvas");
  canvas.width = CANVAS * RATIO;
  canvas.height = CANVAS * RATIO;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.scale(RATIO, RATIO);
  ctx.translate(CANVAS / 2, CANVAS / 2);
  ctx.lineJoin = "round";

  const r = 15;
  ctx.lineWidth = 2.6;
  ctx.strokeStyle = OUTLINE; // dark seam first, for separation over the chart
  ctx.fillStyle = APP6_FILL[identity];

  const trace = () => {
    ctx.beginPath();
    if (identity === "neutral") {
      ctx.rect(-r, -r, 2 * r, 2 * r);
    } else {
      // quatrefoil: four lobes on the axes
      const lobe = r * 0.62;
      const off = r * 0.52;
      for (const [dx, dy] of [
        [0, -off],
        [off, 0],
        [0, off],
        [-off, 0],
      ]) {
        ctx.moveTo(dx + lobe, dy);
        ctx.arc(dx, dy, lobe, 0, Math.PI * 2);
      }
    }
  };

  trace();
  ctx.fill();
  ctx.stroke();

  ctx.lineWidth = 1.7;
  ctx.strokeStyle = APP6_STROKE[identity];
  if (APP6_DASHED.has(identity)) ctx.setLineDash([4, 3]);
  trace();
  ctx.stroke();
  ctx.setLineDash([]);

  // centre dot, so a frame with no fill contrast still reads as a contact
  ctx.beginPath();
  ctx.arc(0, 0, 1.8, 0, Math.PI * 2);
  ctx.fillStyle = APP6_STROKE[identity];
  ctx.fill();

  return ctx.getImageData(0, 0, canvas.width, canvas.height);
}

export function registerApp6Icons(map: MlMap) {
  for (const id of APP6_IDENTITIES) {
    const key = app6IconId(id);
    if (map.hasImage(key)) continue;
    const img = drawApp6(id);
    if (img) map.addImage(key, img, { pixelRatio: RATIO });
  }
}

/** APP-6D frame as a data URL, for the legend. */
export function app6IconDataUrl(identity: App6Identity): string | null {
  if (typeof document === "undefined") return null;
  const src = document.createElement("canvas");
  src.width = CANVAS * RATIO;
  src.height = CANVAS * RATIO;
  const sctx = src.getContext("2d");
  const img = drawApp6(identity);
  if (!sctx || !img) return null;
  sctx.putImageData(img, 0, 0);
  const out = document.createElement("canvas");
  out.width = CANVAS;
  out.height = CANVAS;
  const octx = out.getContext("2d");
  if (!octx) return null;
  octx.drawImage(src, 0, 0, CANVAS, CANVAS);
  return out.toDataURL();
}

/**
 * Register one icon per (class x queue status). Ten classes by five statuses
 * is fifty small images, generated once on map load — cheap next to keeping
 * fifty PNGs in the repo, and it means the palette lives in one place.
 */
export function registerShipIcons(map: MlMap) {
  for (const c of VESSEL_CLASSES) {
    for (const [colorKey, color] of Object.entries(STATUS_COLOR)) {
      const id = iconId(c, colorKey);
      if (map.hasImage(id)) continue;
      const img = drawIcon(c, color);
      if (img) map.addImage(id, img, { pixelRatio: RATIO });
    }
  }
}

// ---------------------------------------------------------------------------
// legend
// ---------------------------------------------------------------------------

/** Classes worth showing in the legend, with a representative length. */
export const LEGEND_CLASSES: { c: VesselClass; label: string; loa: number }[] = [
  { c: "tanker", label: "Tanker", loa: 250 },
  { c: "cargo", label: "Cargo", loa: 190 },
  { c: "passenger", label: "Passenger", loa: 120 },
  { c: "special", label: "Military / patrol", loa: 80 },
  { c: "high_speed", label: "High-speed craft", loa: 45 },
  { c: "tug", label: "Tug / pilot", loa: 30 },
  { c: "fishing", label: "Fishing", loa: 24 },
  { c: "unknown", label: "Unassociated (type unknown)", loa: 0 },
];

/**
 * The same icon as a data URL, for the legend. Drawn through ``drawIcon`` so
 * the legend cannot drift away from what the map actually renders.
 */
export function shipIconDataUrl(c: VesselClass, color: string, scale = 1): string | null {
  if (typeof document === "undefined") return null; // SSR pass
  const src = document.createElement("canvas");
  src.width = CANVAS * RATIO;
  src.height = CANVAS * RATIO;
  const sctx = src.getContext("2d");
  const img = drawIcon(c, color);
  if (!sctx || !img) return null;
  sctx.putImageData(img, 0, 0);

  const out = document.createElement("canvas");
  out.width = CANVAS;
  out.height = CANVAS;
  const octx = out.getContext("2d");
  if (!octx) return null;
  octx.translate(CANVAS / 2, CANVAS / 2);
  octx.scale(scale, scale);
  octx.drawImage(src, -CANVAS / 2, -CANVAS / 2, CANVAS, CANVAS);
  return out.toDataURL();
}
