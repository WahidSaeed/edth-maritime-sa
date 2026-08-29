"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useState } from "react";
import type { FeatureCollection } from "geojson";
import { useWatchScene } from "@/hooks/useWatchScene";
import { getTrack } from "@/lib/api";
import type { InterferenceSample } from "@/lib/types";
import TopBar from "@/components/TopBar";
import QueueList from "@/components/QueueList";
import EvidenceDrawer from "@/components/EvidenceDrawer";
import ForensicPanel from "@/components/ForensicPanel";
import Legend from "@/components/Legend";
import InterferenceProbe from "@/components/InterferenceProbe";

const MapView = dynamic(() => import("@/components/MapView"), { ssr: false });

type Mode = "watch" | "forensic";

export default function Page() {
  const { scene, geo, interference, error, loading, refresh } = useWatchScene();
  const [mode, setMode] = useState<Mode>("watch");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [trackFC, setTrackFC] = useState<FeatureCollection | null>(null);
  const [probe, setProbe] = useState<{
    lat: number;
    lon: number;
    sample: InterferenceSample;
  } | null>(null);

  const onSelect = useCallback((id: string) => {
    setSelectedId((cur) => (cur === id ? null : id));
  }, []);

  useEffect(() => {
    if (!selectedId || !scene) {
      setTrackFC(null);
      return;
    }
    const c = scene.contacts.find((x) => x.contact_id === selectedId);
    if (!c?.has_track) {
      setTrackFC(null);
      return;
    }
    let live = true;
    getTrack(selectedId)
      .then((fc) => live && setTrackFC(fc))
      .catch(() => live && setTrackFC(null));
    return () => {
      live = false;
    };
  }, [selectedId, scene]);

  return (
    <>
      <TopBar scene={scene} onRefresh={refresh} />
      <div className="workspace">
        <div className="map-wrap">
          {error && <div className="err">Backend error: {error}</div>}
          {loading && <div className="loading">Loading scene…</div>}
          {scene && geo && interference && (
            <MapView
              geo={geo}
              interference={interference}
              scene={scene}
              selectedId={selectedId}
              trackFC={trackFC}
              onSelect={onSelect}
              onProbe={setProbe}
            />
          )}
          <Legend />
          <InterferenceProbe probe={probe} />
        </div>

        {mode === "watch" && selectedId && (
          <EvidenceDrawer contactId={selectedId} onClose={() => setSelectedId(null)} />
        )}

        <div className="sidebar">
          <div className="modeswitch">
            <button
              className={mode === "watch" ? "active" : ""}
              onClick={() => setMode("watch")}
            >
              Watch
            </button>
            <button
              className={mode === "forensic" ? "active" : ""}
              onClick={() => setMode("forensic")}
            >
              Forensic
            </button>
          </div>
          {mode === "watch" ? (
            <div className="scroll">
              {scene ? (
                <QueueList scene={scene} selectedId={selectedId} onSelect={onSelect} />
              ) : (
                <div className="loading">…</div>
              )}
            </div>
          ) : (
            <ForensicPanel />
          )}
        </div>
      </div>
    </>
  );
}
