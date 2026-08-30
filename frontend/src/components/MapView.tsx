"use client";

import { useCallback, useEffect, useRef } from "react";
import maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import type { FeatureCollection } from "geojson";
import {
  AOI_BOUNDS,
  DARK_BASEMAP,
  INITIAL_VIEW,
  MAX_ZOOM,
  MIN_ZOOM,
  boundsCovering,
} from "@/lib/mapStyle";
import { addAppLayers, contactsToGeoJSON } from "@/lib/layers";
import { applyHeads, type Head } from "@/lib/replay";
import { probeInterference } from "@/lib/api";
import type { InterferenceSample, SceneGeo, WatchScene } from "@/lib/types";

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };

/** Zoom to frame a hull on selection. Only ever zooms in -- see the framing
 *  effect. Close enough to read the corridor around a contact, wide enough that
 *  a 20 kn hull does not outrun the frame between playback ticks. */
const FOLLOW_ZOOM = 11.5;

interface Props {
  geo: SceneGeo;
  interference: FeatureCollection;
  scene: WatchScene;
  selectedId: string | null;
  /** The contact the loaded day's scenario is about, ringed on the map. */
  highlightId?: string | null;
  trackFC: FeatureCollection | null;
  /** Contact symbology: house hull silhouettes, or APP-6D affiliation frames. */
  symbology: "hull" | "app6";
  /** Playhead positions per contact; empty when live. */
  heads: Map<string, Head>;
  onSelect: (id: string) => void;
  onProbe: (r: { lat: number; lon: number; sample: InterferenceSample } | null) => void;
}

export default function MapView({
  geo,
  interference,
  scene,
  selectedId,
  highlightId = null,
  trackFC,
  symbology,
  heads,
  onSelect,
  onProbe,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const loadedRef = useRef(false);
  // keep latest callbacks without re-binding map listeners
  const cbRef = useRef({ onSelect, onProbe });
  cbRef.current = { onSelect, onProbe };
  const headsRef = useRef(heads);
  headsRef.current = heads;
  /**
   * Follow mode: keep the selected hull centred as it moves.
   *
   * Armed by selecting a contact, released the moment the operator touches the
   * map. Without that release the camera would fight every pan -- which is why
   * this used to centre once and then let the hull drift out of frame.
   */
  const followRef = useRef(false);
  /** True while a programmatic framing ease is in flight, so the per-frame
   *  follow does not cancel the zoom half way through. */
  const framingRef = useRef(false);

  // --- init ---
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: DARK_BASEMAP,
      center: [INITIAL_VIEW.longitude, INITIAL_VIEW.latitude],
      zoom: INITIAL_VIEW.zoom,
      // Locked to the AOI: pan is clamped to the basin and zoom-out stops
      // where the clamp would start showing as letterboxing.
      maxBounds: AOI_BOUNDS,
      minZoom: MIN_ZOOM,
      maxZoom: MAX_ZOOM,
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    // No NavigationControl: it renders top-left, which is where the day
    // callout sits, and the callout is the more important of the two. Scroll,
    // pinch and double-click zoom all still work.
    map.addControl(new maplibregl.ScaleControl({ unit: "nautical" as any }));

    // Any real gesture hands the camera back to the operator. MapLibre fires
    // these for programmatic moves too, so the user-initiated ones are told
    // apart by carrying an originalEvent.
    for (const ev of ["dragstart", "zoomstart", "rotatestart", "pitchstart"] as const) {
      map.on(ev, (e: { originalEvent?: unknown }) => {
        if (e?.originalEvent) followRef.current = false;
      });
    }
    map.on("moveend", () => {
      framingRef.current = false;
    });

    map.on("load", () => {
      addAppLayers(map, geo, interference);
      (map.getSource("contacts") as GeoJSONSource)?.setData(
        applyHeads(contactsToGeoJSON(scene), headsRef.current),
      );
      // A contact outside the basin must stay reachable — widen the clamp to
      // whatever the scene actually holds rather than hiding it off-frame.
      map.setMaxBounds(boundsCovering(geo.bbox));
      const fb = geo.properties?.focus_bbox;
      if (fb) {
        map.fitBounds(
          [
            [fb[0], fb[1]],
            [fb[2], fb[3]],
          ],
          { padding: 70, duration: 0 },
        );
      }
      loadedRef.current = true;

      map.setLayoutProperty(
        "contact-ship",
        "visibility",
        symbology === "hull" ? "visible" : "none",
      );
      map.setLayoutProperty(
        "contact-app6",
        "visibility",
        symbology === "app6" ? "visible" : "none",
      );

      const pickLayers = ["contact-ship", "contact-app6"];
      map.on("click", (e) => {
        const hits = map.queryRenderedFeatures(e.point, { layers: pickLayers });
        if (hits.length) {
          const id = hits[0].properties?.contact_id as string;
          if (id) cbRef.current.onSelect(id);
          return;
        }
        // empty water: probe the ambient interference field here
        probeInterference(
          Number(e.lngLat.lat.toFixed(4)),
          Number(e.lngLat.lng.toFixed(4)),
        )
          .then((sample) =>
            cbRef.current.onProbe({ lat: e.lngLat.lat, lon: e.lngLat.lng, sample }),
          )
          .catch(() => cbRef.current.onProbe(null));
      });
      for (const l of pickLayers) {
        map.on("mouseenter", l, () => (map.getCanvas().style.cursor = "pointer"));
        map.on("mouseleave", l, () => (map.getCanvas().style.cursor = ""));
      }
    });

    return () => {
      map.remove();
      mapRef.current = null;
      loadedRef.current = false;
    };
    // geo/interference/scene are seeded once; intentionally not deps here
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // --- data updates ---
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    (map.getSource("scene") as GeoJSONSource)?.setData(geo as FeatureCollection);
    map.setMaxBounds(boundsCovering(geo.bbox));
  }, [geo]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    (map.getSource("interference") as GeoJSONSource)?.setData(interference);
  }, [interference]);

  // Contacts ride the playhead: geometry and heading come from each track's
  // vertex at that instant, classification stays as the scene built it.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    (map.getSource("contacts") as GeoJSONSource)?.setData(
      applyHeads(contactsToGeoJSON(scene), heads),
    );
  }, [scene, heads]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    (map.getSource("track") as GeoJSONSource)?.setData(trackFC ?? EMPTY);
  }, [trackFC]);

  // Contact symbology toggle: hull silhouettes <-> APP-6D affiliation frames.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    map.setLayoutProperty("contact-ship", "visibility", symbology === "hull" ? "visible" : "none");
    map.setLayoutProperty("contact-app6", "visibility", symbology === "app6" ? "visible" : "none");
  }, [symbology]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    const f = ["==", ["get", "contact_id"], highlightId ?? "__none__"] as never;
    map.setFilter("contact-highlight", f);
    map.setFilter("contact-highlight-outer", f);
  }, [highlightId]);

  /**
   * Where the camera should sit for a hull: its playhead position when the
   * scrubber has one, else its last reported fix. Reads `heads` through the ref
   * so following stays current without re-running the framing effect.
   */
  const centreOf = useCallback(
    (id: string): [number, number] | null => {
      const head = headsRef.current.get(id);
      if (head) return [head.lon, head.lat];
      const c = scene.contacts.find((x) => x.contact_id === id);
      return c?.last_pos ? [c.last_pos[1], c.last_pos[0]] : null;
    },
    [scene],
  );

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    map.setFilter("contact-selected", ["==", ["get", "contact_id"], selectedId ?? "__none__"]);
    if (!selectedId) {
      followRef.current = false;
      return;
    }
    const centre = centreOf(selectedId);
    if (!centre) return;
    // Frame the hull and start following it. Zoom in only -- an operator who
    // has already zoomed closer than FOLLOW_ZOOM should not be pulled back out.
    followRef.current = true;
    framingRef.current = true;
    map.easeTo({
      center: centre,
      zoom: Math.max(map.getZoom(), FOLLOW_ZOOM),
      duration: 600,
    });
    // `heads` intentionally omitted: this effect frames on *selection*. Keeping
    // the hull centred as it moves is the follow effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, scene]);

  /**
   * Keep the selected hull centred while it moves.
   *
   * `heads` changes every animation frame during playback, so this jumps rather
   * than eases -- the positions are already tweened upstream, and easing on top
   * of that would lag the hull behind its own marker.
   */
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    if (!followRef.current || !selectedId || framingRef.current) return;
    const centre = centreOf(selectedId);
    if (centre) map.jumpTo({ center: centre });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [heads, selectedId]);

  return <div ref={containerRef} className="maplibregl-map" />;
}
