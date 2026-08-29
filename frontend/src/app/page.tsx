"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useWatchScene } from "@/hooks/useWatchScene";
import { getDemoSchedule } from "@/lib/api";
import { sliceOne, sliceTracks, tracksExtent } from "@/lib/replay";
import type { DemoDay, DemoSchedule, InterferenceSample } from "@/lib/types";
import TopBar from "@/components/TopBar";
import QueueList from "@/components/QueueList";
import EvidenceDrawer from "@/components/EvidenceDrawer";
import ForensicPanel from "@/components/ForensicPanel";
import Legend from "@/components/Legend";
import InterferenceProbe from "@/components/InterferenceProbe";
import TimeScrubber from "@/components/TimeScrubber";
import EventCallout from "@/components/EventCallout";

const MapView = dynamic(() => import("@/components/MapView"), { ssr: false });

type Mode = "watch" | "forensic";

export default function Page() {
  // `windowAt` is which window is loaded from the server; `playhead` is where
  // inside it the operator is looking. They are deliberately separate: moving
  // the playhead is free, changing the window costs a ~1 s rebuild, so a drag
  // only touches the first until it leaves the loaded range.
  const [windowAt, setWindowAt] = useState<number | null>(null);
  const [playhead, setPlayhead] = useState<number | null>(null);

  // The demo month's plan, when the backend is serving one. 409 on any other
  // scene source, which is not an error here -- it means "no month", and every
  // month-specific control simply stays off.
  const [schedule, setSchedule] = useState<DemoSchedule | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(600);

  useEffect(() => {
    let live = true;
    getDemoSchedule()
      .then((s) => live && setSchedule(s))
      .catch(() => live && setSchedule(null));
    return () => {
      live = false;
    };
  }, []);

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
  // playhead or the loaded tracks change. Tweened whenever a playhead is set:
  // fixes are minutes apart, and snapping hull to fix turns playback into a
  // slideshow. Tweened positions are flagged and drawn as computed.
  const sliced = useMemo(
    () => sliceTracks(tracks, playhead, playhead !== null),
    [tracks, playhead],
  );
  const trackFC = useMemo(() => sliceOne(sliced, selectedId), [sliced, selectedId]);

  /** Which demo day the console is looking at. */
  const currentDay = useMemo<DemoDay | null>(() => {
    if (!schedule) return null;
    const t = playhead ?? windowAt ?? scene?.now ?? schedule.t1;
    return (
      schedule.days.find((d) => t >= d.t0 && t < d.t1) ??
      schedule.days[schedule.days.length - 1] ??
      null
    );
  }, [schedule, playhead, windowAt, scene?.now]);

  // The scenario's own hull: whatever this day's pipeline run put at the top,
  // alerted on or merely monitored. Read from the scene, never from the plan.
  const highlightId = useMemo(() => {
    if (!currentDay?.vignette || !scene) return null;
    return scene.queue[0]?.contact_id ?? scene.monitoring[0]?.contact_id ?? null;
  }, [currentDay, scene]);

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

  /**
   * Playback. The clock advances the playhead inside the loaded day; crossing
   * midnight loads the next day, which costs a rebuild, so the transport stops
   * advancing while one is in flight rather than running ahead of the data it
   * is drawing.
   */
  useEffect(() => {
    if (!playing || !schedule) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      if (!loading) {
        setPlayhead((cur) => {
          const day =
            schedule.days.find((d) => (cur ?? schedule.t1) >= d.t0 && (cur ?? schedule.t1) < d.t1) ??
            null;
          const from = cur ?? day?.t0 ?? schedule.t0;
          const next = from + dt * speed;
          if (day && next >= day.t1) {
            const following = schedule.days[day.index + 1];
            if (!following) {
              setPlaying(false);
              return day.t1 - 1;
            }
            setWindowAt(following.t0 + 60);
            return following.t0;
          }
          return next;
        });
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, schedule, loading]);

  /** Jump to the next or previous day carrying a scenario. */
  const onStepEvent = useCallback(
    (dir: 1 | -1) => {
      if (!schedule) return;
      const events = schedule.days.filter((d) => d.vignette);
      if (events.length === 0) return;
      const here = playhead ?? windowAt ?? schedule.t1;
      const next =
        dir === 1
          ? events.find((d) => d.t0 > here) ?? events[0]
          : [...events].reverse().find((d) => d.t1 <= here) ?? events[events.length - 1];
      setPlayhead(next.t0 + 3600);
      setWindowAt(next.t0 + 3600);
    },
    [schedule, playhead, windowAt],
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
              highlightId={highlightId}
              trackFC={trackFC}
              heads={sliced.heads}
              onSelect={onSelect}
              onProbe={setProbe}
            />
          )}
          <Legend />
          <InterferenceProbe probe={probe} />
          <EventCallout day={currentDay} scene={scene} onSelect={onSelect} />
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
        schedule={schedule}
        playing={playing}
        onPlayToggle={() => setPlaying((p) => !p)}
        speed={speed}
        onSpeed={setSpeed}
        onStepEvent={onStepEvent}
      />
    </>
  );
}
