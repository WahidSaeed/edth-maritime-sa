import * as turf from "@turf/turf";
import type { Feature, FeatureCollection, Point } from "geojson";
import type { Map as MlMap } from "maplibre-gl";
import type { Contact, WatchScene } from "./types";
import {
  app6IconId,
  iconId,
  registerApp6Icons,
  registerShipIcons,
  type App6Identity,
  type VesselClass,
} from "./shipIcons";

// ---------------------------------------------------------------------------
// palette
// ---------------------------------------------------------------------------

export const STATUS_COLOR: Record<string, string> = {
  "queue-critical": "#ff3b30", // time-critical, feasible
  queue: "#ff9500",
  monitoring: "#3b9dff",
  suppressed: "#8a94a6",
  none: "#5b6472",
};

export const ZONE_COLOR: Record<string, string> = {
  mine_danger: "#ff453a",
  navtex_warning: "#ffcc00",
  anchorage: "#32ade6",
  platform_exclusion: "#bf5af2",
  port_approach: "#30d158",
  restricted: "#ff9f0a",
  occupied_port: "#ff375f",
};

export const INDICATOR_LABEL: Record<string, string> = {
  fast_unassociated_contact: "Fast contact closing on asset",
  corridor_deviation: "Corridor deviation",
  drifting_object: "Drifting object (hazard)",
  loiter: "Loiter / repeat survey",
  ship_to_ship_transfer: "Ship-to-ship transfer",
  gap_then_reappear: "Gap-then-reappear",
  gnss_spoofing_suspected: "GNSS / identity spoofing",
  gnss_identity_theft_victim: "Identity-theft victim",
  gnss_denial_environment: "GNSS denial (exculpated)",
};

export function contactColorKey(c: Contact): string {
  if (c.status === "queue") {
    return c.queue?.time_critical && c.queue?.action_feasible ? "queue-critical" : "queue";
  }
  return c.status;
}

/**
 * APP-6D standard identity for a contact -- the client mirror of
 * ``maritime_sa.app6.standard_identity``. Capped at "suspect": the console
 * never asserts a hostile intent it was built not to infer.
 */
export function app6Identity(c: Contact): App6Identity {
  if (c.kind === "fused") return "pending";
  if (c.status === "queue") return "suspect";
  if (c.is_cooperative) return "neutral";
  if (c.mmsi != null || c.associated_ais || c.last_pos != null) return "unknown";
  return "pending";
}

// ---------------------------------------------------------------------------
// contacts -> GeoJSON
// ---------------------------------------------------------------------------

export function contactsToGeoJSON(scene: WatchScene): FeatureCollection<Point> {
  const features: Feature<Point>[] = [];
  for (const c of scene.contacts) {
    if (!c.last_pos) continue;
    const [lat, lon] = c.last_pos;
    features.push({
      type: "Feature",
      geometry: { type: "Point", coordinates: [lon, lat] },
      properties: {
        contact_id: c.contact_id,
        label: c.name || c.contact_id,
        status: c.status,
        colorKey: contactColorKey(c),
        rank: c.queue?.rank ?? 0,
        cog: c.last_cog_deg ?? 0,
        hasCog: c.last_cog_deg != null && (c.last_sog_kn ?? 0) > 0.5,
        cooperative: c.is_cooperative,
        priority: c.queue?.priority ?? 0,
        vesselClass: (c.vessel_class ?? "unknown") as VesselClass,
        // icon-size interpolates on this, so it must always be a number.
        // UNKNOWN_LOA_M is a drawing default only -- loaKnown carries whether
        // we actually have a length, so the UI never states one we invented.
        loa: c.loa_m ?? UNKNOWN_LOA_M,
        loaKnown: c.loa_m != null,
        icon: iconId((c.vessel_class ?? "unknown") as VesselClass, contactColorKey(c)),
        app6Icon: app6IconId(app6Identity(c)),
      },
    });
  }
  return { type: "FeatureCollection", features };
}

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };

// Length overall (m) -> icon scale. Deliberately compressed: a 250 m tanker
// is ~10x the length of a 25 m trawler, but drawn 10x it would swamp the map,
// so the ramp is roughly logarithmic. It preserves the ordering an operator
// needs -- big ship, normal ship, small boat -- without pretending to be a
// scale drawing.
const UNKNOWN_LOA_M = 60;

const LOA_SCALE: any = [
  "interpolate",
  ["linear"],
  ["get", "loa"],
  5, 0.152,
  25, 0.208,
  60, 0.272,
  100, 0.328,
  150, 0.384,
  200, 0.44,
  300, 0.512,
];

// Zoom multiplier on top: readable at basin scale, not gigantic at berth scale.
const sizedAt = (k: number): any => ["*", LOA_SCALE, k];

export const CONTACT_ICON_SIZE: any = [
  "interpolate",
  ["linear"],
  ["zoom"],
  4, sizedAt(0.62),
  7, sizedAt(0.92),
  10, sizedAt(1.25),
];

// Selection ring, sized off the same ramp so it hugs the hull it is marking
// instead of sitting at a fixed radius that swallows a trawler and clips a
// tanker. ICON_BOX_HALF is half the icon image (72 px box), so the ring
// circumscribes the longest hull in that box; RING_GAP is a constant screen
// margin, which also keeps the ring findable around the smallest contacts.
// Zoom expressions must stay at the top level of a paint property, so the
// zoom interpolation wraps the per-contact term rather than nesting inside it.
const ICON_BOX_HALF = 34;
const RING_GAP = 4;
const ringAt = (k: number): any => ["+", ["*", LOA_SCALE, k * ICON_BOX_HALF], RING_GAP];

export const CONTACT_RING_RADIUS: any = [
  "interpolate",
  ["linear"],
  ["zoom"],
  4, ringAt(0.62),
  7, ringAt(0.92),
  10, ringAt(1.25),
];

// ---------------------------------------------------------------------------
// map wiring
// ---------------------------------------------------------------------------

export function addAppLayers(map: MlMap, sceneGeo: FeatureCollection, interference: FeatureCollection) {
  // must precede the contact layer that references these images by id
  registerShipIcons(map);
  registerApp6Icons(map);

  map.addSource("scene", { type: "geojson", data: sceneGeo });
  map.addSource("interference", { type: "geojson", data: interference });
  map.addSource("contacts", { type: "geojson", data: EMPTY });
  map.addSource("track", { type: "geojson", data: EMPTY });

  // corridor buffer polygon, derived client-side from the centreline
  const corridor = sceneGeo.features.find((f) => f.properties?.layer === "corridor");
  let corridorBuffer: FeatureCollection = EMPTY;
  if (corridor && corridor.geometry.type === "LineString") {
    const hw = Number(corridor.properties?.half_width_nm ?? 3);
    const buffered = turf.buffer(corridor as Feature, hw * 1.852, { units: "kilometers" });
    if (buffered) corridorBuffer = turf.featureCollection([buffered]);
  }
  map.addSource("corridor-buffer", { type: "geojson", data: corridorBuffer });

  // --- GNSS interference field ---
  map.addLayer({
    id: "interference-fill",
    type: "fill",
    source: "interference",
    paint: {
      "fill-color": "#ff3b30",
      "fill-opacity": ["interpolate", ["linear"], ["get", "mean"], 0.2, 0.05, 0.7, 0.28],
    },
  });
  map.addLayer({
    id: "interference-line",
    type: "line",
    source: "interference",
    filter: ["==", ["get", "present"], true],
    paint: { "line-color": "#ff6b6b", "line-opacity": 0.25, "line-width": 0.5 },
  });

  // --- corridor ---
  map.addLayer({
    id: "corridor-buffer",
    type: "fill",
    source: "corridor-buffer",
    paint: { "fill-color": "#4aa3ff", "fill-opacity": 0.06 },
  });
  map.addLayer({
    id: "corridor-line",
    type: "line",
    source: "scene",
    filter: ["==", ["get", "layer"], "corridor"],
    paint: {
      "line-color": "#4aa3ff",
      "line-width": 1.5,
      "line-dasharray": [3, 2],
      "line-opacity": 0.8,
    },
  });

  // --- geofenced zones ---
  const zoneColorExpr: any = ["match", ["get", "kind"]];
  for (const [k, v] of Object.entries(ZONE_COLOR)) zoneColorExpr.push(k, v);
  zoneColorExpr.push("#888");
  map.addLayer({
    id: "zone-fill",
    type: "fill",
    source: "scene",
    filter: ["==", ["get", "layer"], "zone"],
    paint: { "fill-color": zoneColorExpr, "fill-opacity": 0.12 },
  });
  map.addLayer({
    id: "zone-line",
    type: "line",
    source: "scene",
    filter: ["==", ["get", "layer"], "zone"],
    paint: { "line-color": zoneColorExpr, "line-width": 1, "line-opacity": 0.7 },
  });
  map.addLayer({
    id: "zone-label",
    type: "symbol",
    source: "scene",
    filter: ["==", ["get", "layer"], "zone"],
    layout: {
      "symbol-placement": "point",
      "text-field": ["get", "name"],
      "text-size": 10,
      "text-max-width": 8,
    },
    paint: { "text-color": "#c8d0dc", "text-halo-color": "#0b0f14", "text-halo-width": 1.2 },
  });

  // --- camera fields of view ---
  map.addLayer({
    id: "camera-fov",
    type: "fill",
    source: "scene",
    filter: ["==", ["get", "layer"], "camera_fov"],
    paint: { "fill-color": "#ffd60a", "fill-opacity": 0.06 },
  });

  // --- track history for the selected contact ---
  map.addLayer({
    id: "track-line",
    type: "line",
    source: "track",
    filter: ["==", ["get", "layer"], "track"],
    paint: { "line-color": "#e6edf6", "line-width": 1.5, "line-opacity": 0.9 },
  });
  map.addLayer({
    id: "track-gap",
    type: "line",
    source: "track",
    filter: ["==", ["get", "layer"], "track_gap"],
    paint: {
      "line-color": [
        "match",
        ["get", "classification"],
        "unexplained",
        "#ff3b30",
        "#8a94a6",
      ],
      "line-width": 2,
      "line-dasharray": [2, 2],
      "line-opacity": 0.9,
    },
  });

  // --- basin ports ---
  map.addLayer({
    id: "port",
    type: "circle",
    source: "scene",
    filter: ["==", ["get", "layer"], "port"],
    paint: {
      "circle-radius": 3,
      "circle-color": "#8a94a6",
      "circle-stroke-color": "#0b0f14",
      "circle-stroke-width": 1,
    },
  });
  map.addLayer({
    id: "port-label",
    type: "symbol",
    source: "scene",
    minzoom: 5.5,
    filter: ["==", ["get", "layer"], "port"],
    layout: {
      "text-field": ["get", "name"],
      "text-size": 9,
      "text-offset": [0, 0.9],
      "text-anchor": "top",
    },
    paint: { "text-color": "#9aa4b2", "text-halo-color": "#0b0f14", "text-halo-width": 1.1 },
  });

  // --- occupied ports ---
  map.addLayer({
    id: "occupied-port",
    type: "circle",
    source: "scene",
    filter: ["==", ["get", "layer"], "occupied_port"],
    paint: {
      "circle-radius": 5,
      "circle-color": "#ff375f",
      "circle-stroke-color": "#fff",
      "circle-stroke-width": 1,
    },
  });
  map.addLayer({
    id: "occupied-port-label",
    type: "symbol",
    source: "scene",
    filter: ["==", ["get", "layer"], "occupied_port"],
    layout: {
      "text-field": ["concat", "occ. port: ", ["get", "name"]],
      "text-size": 10,
      "text-offset": [0, 1.1],
      "text-anchor": "top",
    },
    paint: { "text-color": "#ff8fa3", "text-halo-color": "#0b0f14", "text-halo-width": 1.2 },
  });

  // --- protected assets ---
  map.addLayer({
    id: "protected-asset",
    type: "symbol",
    source: "scene",
    filter: ["==", ["get", "layer"], "protected_asset"],
    layout: { "text-field": "◆", "text-size": 16, "text-allow-overlap": true },
    paint: { "text-color": "#30d158", "text-halo-color": "#0b0f14", "text-halo-width": 1.5 },
  });

  // --- cameras ---
  map.addLayer({
    id: "camera-point",
    type: "symbol",
    source: "scene",
    filter: ["==", ["get", "layer"], "camera"],
    layout: { "text-field": "▲", "text-size": 11, "text-allow-overlap": true },
    paint: { "text-color": "#ffd60a", "text-halo-color": "#0b0f14", "text-halo-width": 1.2 },
  });

  // --- contacts: hull silhouette, selection ring, rank label ---
  // Hull silhouette: shape = vessel class, size = length, colour = verdict.
  // Rotated to COG, so the fleet reads as a traffic picture rather than dots.
  map.addLayer({
    id: "contact-ship",
    type: "symbol",
    source: "contacts",
    layout: {
      "icon-image": ["get", "icon"],
      "icon-size": CONTACT_ICON_SIZE,
      "icon-rotate": ["get", "cog"],
      "icon-rotation-alignment": "map",
      // never drop a contact for label collision: a hidden hull in a
      // 14-strong cluster is exactly the one somebody needs to see
      "icon-allow-overlap": true,
      "icon-ignore-placement": true,
    },
    paint: {
      // A hull sitting between two fixes -- because the playhead is mid-leg,
      // or because the server interpolated the vertex -- is drawn slightly
      // back. Where it is shown is a computation, not a report, and the
      // difference should be visible without being loud.
      "icon-opacity": ["case", ["get", "interpolated"], 0.82, 1.0],
    },
  });
  // Alternate symbology: the APP-6D affiliation frame. Hidden by default;
  // MapView flips visibility between this and contact-ship. North-up (frames
  // are not rotated to course) and not size-coded -- identity is the whole
  // message here, length lives in the drawer.
  map.addLayer({
    id: "contact-app6",
    type: "symbol",
    source: "contacts",
    layout: {
      visibility: "none",
      "icon-image": ["get", "app6Icon"],
      "icon-size": [
        "interpolate",
        ["linear"],
        ["zoom"],
        4, 0.5,
        7, 0.72,
        10, 0.95,
      ],
      "icon-allow-overlap": true,
      "icon-ignore-placement": true,
    },
    paint: {
      "icon-opacity": ["case", ["get", "interpolated"], 0.82, 1.0],
    },
  });
  // The hull the loaded day's scenario is about. Distinct from selection: the
  // operator picks the selection, the scenario picks this, and on a busy day
  // "which of these forty ships is the one" is the whole question.
  map.addLayer({
    id: "contact-highlight",
    type: "circle",
    source: "contacts",
    filter: ["==", ["get", "contact_id"], "__none__"],
    paint: {
      "circle-radius": CONTACT_RING_RADIUS,
      "circle-color": "rgba(0,0,0,0)",
      "circle-stroke-color": "#ffb454",
      "circle-stroke-width": 2,
      "circle-stroke-opacity": 0.9,
    },
  });
  map.addLayer({
    id: "contact-highlight-outer",
    type: "circle",
    source: "contacts",
    filter: ["==", ["get", "contact_id"], "__none__"],
    paint: {
      "circle-radius": ["+", CONTACT_RING_RADIUS, 9],
      "circle-color": "rgba(0,0,0,0)",
      "circle-stroke-color": "#ffb454",
      "circle-stroke-width": 1,
      "circle-stroke-opacity": 0.42,
    },
  });
  map.addLayer({
    id: "contact-selected",
    type: "circle",
    source: "contacts",
    filter: ["==", ["get", "contact_id"], "__none__"],
    paint: {
      "circle-radius": CONTACT_RING_RADIUS,
      "circle-color": "rgba(0,0,0,0)",
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 2,
    },
  });
  map.addLayer({
    id: "contact-label",
    type: "symbol",
    source: "contacts",
    layout: {
      "text-field": [
        "case",
        [">", ["get", "rank"], 0],
        ["concat", "#", ["to-string", ["get", "rank"]], "  ", ["get", "label"]],
        ["get", "label"],
      ],
      "text-size": 10,
      "text-offset": [0, 2.0],
      "text-anchor": "top",
      "text-optional": true,
    },
    paint: { "text-color": "#e6edf6", "text-halo-color": "#0b0f14", "text-halo-width": 1.3 },
  });
}
