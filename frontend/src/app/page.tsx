"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useWatchScene } from "@/hooks/useWatchScene";
import { sliceOne, sliceTracks, tracksExtent } from "@/lib/replay";
import type { InterferenceSample } from "@/lib/types";
import TopBar from "@/components/TopBar";
import QueueList from "@/components/QueueList";
import EvidenceDrawer from "@/components/EvidenceDrawer";
import ForensicPanel from "@/components/ForensicPanel";
import Legend from "@/components/Legend";
import InterferenceProbe from "@/components/InterferenceProbe";
import TimeScrubber from "@/components/TimeScrubber";
import Link from "next/link";

const MapView = dynamic(() => import("@/components/MapView"), { ssr: false });

type Mode = "watch" | "forensic";

export default function Page() {
  // `windowAt` is which window is loaded from the server; `playhead` is where
  // inside it the operator is looking. They are deliberately separate: moving
  // the playhead is free, changing the window costs a ~1 s rebuild, so a drag
  // only touches the first until it leaves the loaded range.
  const [windowAt, setWindowAt] = useState<number | null>(null);
  const [playhead, setPlayhead] = useState<number | null>(null);

  const { scene, geo, interference, tracks, coverage, error, loading, refresh } =
    useWatchScene(windowAt);
  const [mode, setMode] = useState<Mode>("watch");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [probe, setProbe] = useState<{
    lat: number;
    lon: number;
    sample: InterferenceSample;
  } | null>(null);

  const onSelect = useCallback((id: string) => {
    setSelectedId((cur) => (cur === id ? null : id));
  }, []);

  const extent = useMemo(() => tracksExtent(tracks), [tracks]);

  // Everything the map draws at the playhead, recomputed only when the
  // playhead or the loaded tracks change.
  const sliced = useMemo(() => sliceTracks(tracks, playhead), [tracks, playhead]);
  const trackFC = useMemo(() => sliceOne(sliced, selectedId), [sliced, selectedId]);

  /** Dragging: client-side only, no network. */
  const onScrub = useCallback((t: number | null) => setPlayhead(t), []);

  /**
   * Release: reload the window only if the playhead has left the one we hold.
   * Inside it, the slice we already computed is the answer.
   */
  const onCommit = useCallback(
    (t: number | null) => {
      setPlayhead(t);
      if (t === null) {
        setWindowAt(null);
        return;
      }
      if (!extent || t < extent[0] || t > extent[1]) setWindowAt(t);
    },
    [extent],
  );

  // A contact that has not been heard from at the playhead is not on the map,
  // so drop the selection rather than leave a drawer describing a ship the
  // operator cannot see.
  useEffect(() => {
    if (selectedId && playhead !== null && !sliced.heads.has(selectedId)) {
      setSelectedId(null);
    }
  }, [selectedId, playhead, sliced]);

  return (
    <>
      <TopBar scene={scene} onRefresh={refresh} playhead={playhead} />
      <div className="workspace">
        <div className="map-wrap">
          {error && <div className="err">Backend error: {error}</div>}
          {loading && !scene && <div className="loading">Loading scene…</div>}
          {scene && geo && interference && (
            <MapView
              geo={geo}
              interference={interference}
              scene={scene}
              selectedId={selectedId}
              trackFC={trackFC}
              heads={sliced.heads}
              onSelect={onSelect}
              onProbe={setProbe}
            />
          )}
          <Legend />
          <InterferenceProbe probe={probe} />
        </div>

        {mode === "watch" && selectedId && (
          <EvidenceDrawer
            contactId={selectedId}
            at={windowAt}
            onClose={() => setSelectedId(null)}
          />
        )}

        <div className="sidebar">
          <div className="modeswitch">
            <Link href="/edge-node">Edge node</Link>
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
            <div className={`scroll${playhead !== null ? " replaying" : ""}`}>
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

      <TimeScrubber
        coverage={coverage}
        playhead={playhead}
        windowExtent={extent}
        onScrub={onScrub}
        onCommit={onCommit}
        loading={loading}
      />
    </>
  );
}
