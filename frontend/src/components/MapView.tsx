"use client";

import { useEffect, useRef } from "react";
import maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import type { FeatureCollection } from "geojson";
import { DARK_BASEMAP, INITIAL_VIEW } from "@/lib/mapStyle";
import { addAppLayers, contactsToGeoJSON } from "@/lib/layers";
import { probeInterference } from "@/lib/api";
import type { InterferenceSample, SceneGeo, WatchScene } from "@/lib/types";

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };

interface Props {
  geo: SceneGeo;
  interference: FeatureCollection;
  scene: WatchScene;
  selectedId: string | null;
  trackFC: FeatureCollection | null;
  onSelect: (id: string) => void;
  onProbe: (r: { lat: number; lon: number; sample: InterferenceSample } | null) => void;
}

export default function MapView({
  geo,
  interference,
  scene,
  selectedId,
  trackFC,
  onSelect,
  onProbe,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const loadedRef = useRef(false);
  // keep latest callbacks without re-binding map listeners
  const cbRef = useRef({ onSelect, onProbe });
  cbRef.current = { onSelect, onProbe };

  // --- init ---
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: DARK_BASEMAP,
      center: [INITIAL_VIEW.longitude, INITIAL_VIEW.latitude],
      zoom: INITIAL_VIEW.zoom,
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
    map.addControl(new maplibregl.ScaleControl({ unit: "nautical" as any }));

    map.on("load", () => {
      addAppLayers(map, geo, interference);
      (map.getSource("contacts") as GeoJSONSource)?.setData(contactsToGeoJSON(scene));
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

      const pickLayers = ["contact-dot", "contact-heading"];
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
  }, [geo]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    (map.getSource("interference") as GeoJSONSource)?.setData(interference);
  }, [interference]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    (map.getSource("contacts") as GeoJSONSource)?.setData(contactsToGeoJSON(scene));
  }, [scene]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    (map.getSource("track") as GeoJSONSource)?.setData(trackFC ?? EMPTY);
  }, [trackFC]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;
    map.setFilter("contact-selected", ["==", ["get", "contact_id"], selectedId ?? "__none__"]);
    if (selectedId) {
      const c = scene.contacts.find((x) => x.contact_id === selectedId);
      if (c?.last_pos) {
        map.easeTo({ center: [c.last_pos[1], c.last_pos[0]], duration: 500 });
      }
    }
  }, [selectedId, scene]);

  return <div ref={containerRef} className="maplibregl-map" />;
}
