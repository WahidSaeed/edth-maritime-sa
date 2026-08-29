// Client-side playhead for the time scrubber.
//
// A scene rebuild on the server costs ~0.9 s, dominated by the scoring
// pipeline rather than by I/O, so asking for a new scene at every scrub step
// is not an option -- a hundred-step drag would be a minute and a half of
// server work. Instead the console fetches one window's tracks once
// (`GET /tracks`, timestamps included) and moves the playhead through them
// here, which is a binary search per contact and costs nothing.
//
// What this does NOT do is re-score anything. The queue verdicts, the ledger
// and the evidence cards belong to the instant the window was built, and
// dragging the playhead does not recompute them. The UI has to say so rather
// than let a stale verdict sit next to a moved ship as though the two agreed.

import type { Feature, FeatureCollection, LineString, Point } from "geojson";
import type { TrackProps, TracksGeo } from "./types";

/** Where one contact is at the playhead, derived from its own track. */
export interface Head {
  contact_id: string;
  lon: number;
  lat: number;
  /** Reported COG if the transmitter gave one, else the derived course. */
  cog: number | null;
  /** Timestamp of the fix being shown. */
  t: number;
  /** How far behind the playhead that fix is, in seconds. */
  staleS: number;
  /** True when this vertex was interpolated rather than received. */
  interpolated: boolean;
}

export interface Sliced {
  /** Track lines and gaps truncated at the playhead. */
  fc: FeatureCollection;
  /** Position of each contact at the playhead, keyed by contact_id. */
  heads: Map<string, Head>;
}

const EMPTY_FC: FeatureCollection = { type: "FeatureCollection", features: [] };

/**
 * Index of the last element of `times` that is <= `t`, or -1 if none are.
 * `times` is ascending (the server builds it from an ordered track).
 */
export function lastIndexAtOrBefore(times: number[], t: number): number {
  let lo = 0;
  let hi = times.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= t) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}

/** The full scrubbable extent of a fetched window. */
export function tracksExtent(tracks: TracksGeo | null): [number, number] | null {
  const p = tracks?.properties;
  if (!p || p.t_start == null || p.t_end == null || p.t_end <= p.t_start) return null;
  return [p.t_start, p.t_end];
}

/**
 * Truncate every track at `playhead` and report where each contact then is.
 *
 * `playhead === null` means "show the whole window", which is what the live
 * view wants. A contact whose track starts after the playhead is omitted
 * entirely rather than drawn at its first future position: showing a ship
 * before it was ever heard would be inventing an observation.
 */
export function sliceTracks(tracks: TracksGeo | null, playhead: number | null): Sliced {
  if (!tracks) return { fc: EMPTY_FC, heads: new Map() };

  const features: Feature[] = [];
  const heads = new Map<string, Head>();

  for (const f of tracks.features) {
    // `layer` discriminates track lines from gap segments; TrackProps pins it
    // to "track", so widen it here rather than fight the literal type.
    const props = f.properties as unknown as Omit<TrackProps, "layer"> & {
      layer: string;
      t_start: number | null;
      t_end: number | null;
    };

    if (props.layer === "track_gap") {
      // A gap is only knowable once it has opened; before that the operator
      // is simply waiting for the next message.
      if (playhead === null || (props.t_start != null && props.t_start <= playhead)) {
        features.push(f);
      }
      continue;
    }
    if (props.layer !== "track") {
      features.push(f);
      continue;
    }

    const line = f.geometry as LineString;
    const times = props.times ?? [];
    const cut =
      playhead === null ? times.length - 1 : lastIndexAtOrBefore(times, playhead);
    if (cut < 0) continue; // not yet heard from at this instant

    const coords = line.coordinates.slice(0, cut + 1);
    // A single point is not a LineString; MapLibre tolerates it but it draws
    // nothing, so keep it out of the source rather than emit dead geometry.
    if (coords.length >= 2) {
      features.push({
        ...f,
        geometry: { type: "LineString", coordinates: coords },
        properties: { ...props, n_points: coords.length },
      } as Feature);
    }

    const [lon, lat] = line.coordinates[cut] as [number, number];
    const t = times[cut];
    heads.set(props.contact_id, {
      contact_id: props.contact_id,
      lon,
      lat,
      cog: props.cogs?.[cut] ?? props.derived_cogs?.[cut] ?? null,
      t,
      staleS: playhead === null ? 0 : Math.max(0, playhead - t),
      interpolated: props.sources?.[cut] === "interp",
    });
  }

  return { fc: { type: "FeatureCollection", features }, heads };
}

/** Just the currently selected contact's sliced track, for the map's track layer. */
export function sliceOne(sliced: Sliced, contactId: string | null): FeatureCollection {
  if (!contactId) return EMPTY_FC;
  return {
    type: "FeatureCollection",
    features: sliced.fc.features.filter(
      (f) => (f.properties as { contact_id?: string })?.contact_id === contactId,
    ),
  };
}

/**
 * Move contact point features onto their playhead positions.
 *
 * Only geometry and heading move. The classification properties come from the
 * scene build and are left exactly as they were -- see the note at the top of
 * this file about why the UI must not imply they were recomputed.
 */
export function applyHeads(
  contacts: FeatureCollection<Point>,
  heads: Map<string, Head>,
): FeatureCollection<Point> {
  if (heads.size === 0) return contacts;
  const features: Feature<Point>[] = [];
  for (const f of contacts.features) {
    const id = (f.properties as { contact_id?: string })?.contact_id;
    const head = id ? heads.get(id) : undefined;
    if (!head) continue; // no track at this instant -> not on the map yet
    features.push({
      ...f,
      geometry: { type: "Point", coordinates: [head.lon, head.lat] },
      properties: {
        ...f.properties,
        cog: head.cog ?? 0,
        hasCog: head.cog != null,
        replayT: head.t,
        interpolated: head.interpolated,
      },
    });
  }
  return { type: "FeatureCollection", features };
}
