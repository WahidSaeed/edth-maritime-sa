"use client";

import { useEffect, useRef } from "react";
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

interface Props {
  geo: SceneGeo;
  interference: FeatureCollection;
  scene: WatchScene;
  selectedId: string | null;
  /** The contact the loaded day's scenario is about, ringed on the map. */
  highlightId?: string | null;
  trackFC: FeatureCollection | null;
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
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
    map.addControl(new maplibregl.ScaleControl({ unit: "nautical" as any }));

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

      const pickLayers = ["contact-ship"];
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

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    const f = ["==", ["get", "contact_id"], highlightId ?? "__none__"] as never;
    map.setFilter("contact-highlight", f);
    map.setFilter("contact-highlight-outer", f);
  }, [highlightId]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    map.setFilter("contact-selected", ["==", ["get", "contact_id"], selectedId ?? "__none__"]);
    if (selectedId) {
      const head = heads.get(selectedId);
      const c = scene.contacts.find((x) => x.contact_id === selectedId);
      const centre: [number, number] | null = head
        ? [head.lon, head.lat]
        : c?.last_pos
          ? [c.last_pos[1], c.last_pos[0]]
          : null;
      if (centre) map.easeTo({ center: centre, duration: 500 });
    }
    // `heads` intentionally omitted: recentring on every scrub step would
    // fight the operator's pan.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, scene]);

  return <div ref={containerRef} className="maplibregl-map" />;
}
