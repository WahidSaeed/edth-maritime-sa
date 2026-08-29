"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clock, duration } from "@/lib/format";
import type { DemoSchedule, ReplayCoverage } from "@/lib/types";

/**
 * Time scrubber: drag back through recorded history, release at the right
 * edge to return to live.
 *
 * Two things this is careful about.
 *
 * The track is drawn from `coverage.days`, which are the days the system
 * actually recorded, as islands with real gaps between them. The store holds
 * only what the receivers heard -- no free API serves historical Black Sea
 * AIS -- so a smooth continuous bar would imply observation that never
 * happened, which is the same "absence of evidence" failure the ledger is
 * built to avoid, reintroduced in the UI. Unrecorded stretches are drawn as
 * hatched dead zones and cannot be dropped on.
 *
 * And the right-hand end is a real state, not a position: releasing there
 * clears the playhead entirely and the console goes back to polling live,
 * rather than pinning itself to whatever "now" happened to be at load.
 */

interface Props {
  coverage: ReplayCoverage | null;
  /** Playhead in epoch seconds, or null when live. */
  playhead: number | null;
  /** Extent of the currently loaded window, if one is loaded. */
  windowExtent: [number, number] | null;
  /** Fired continuously while dragging -- cheap, client-side only. */
  onScrub: (t: number | null) => void;
  /** Fired on release: may trigger a window refetch, so it is debounced. */
  onCommit: (t: number | null) => void;
  /** True while a new window is being fetched. */
  loading?: boolean;
  /** Demo month plan, when one is being served. Null for every other source. */
  schedule?: DemoSchedule | null;
  /** Transport state, owned by the page because the clock drives the map. */
  playing?: boolean;
  onPlayToggle?: () => void;
  speed?: number;
  onSpeed?: (x: number) => void;
  /** Jump to the next/previous day carrying a vignette. */
  onStepEvent?: (dir: 1 | -1) => void;
}

/** Playback rates, in scene-seconds per real second. */
export const SPEEDS = [60, 600, 3600] as const;

/** Fraction of the bar within which a release snaps back to live. */
const SNAP_FRACTION = 0.02;

export default function TimeScrubber({
  coverage,
  playhead,
  windowExtent,
  onScrub,
  onCommit,
  loading = false,
  schedule = null,
  playing = false,
  onPlayToggle,
  speed = 600,
  onSpeed,
  onStepEvent,
}: Props) {
  const barRef = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState(false);
  // `live` is the right-hand anchor. Frozen while dragging so the bar does not
  // shift under the operator's cursor as wall-clock advances.
  //
  // It stays null until mount: reading the wall clock during the server render
  // and again while hydrating yields two different seconds, which React reports
  // as a hydration mismatch. "Now" is a client-only fact, so nothing derived
  // from it may appear in the server-rendered markup.
  const [liveT, setLiveT] = useState<number | null>(null);

  const isDemo = !!schedule;

  useEffect(() => {
    // The demo month is a fixed span, not a window onto the wall clock: its
    // right-hand end is the last simulated day and must not creep forward.
    if (dragging || isDemo) return;
    setLiveT(Date.now() / 1000);
    const id = setInterval(() => setLiveT(Date.now() / 1000), 1000);
    return () => clearInterval(id);
  }, [dragging, isDemo]);

  useEffect(() => {
    if (coverage?.live) setLiveT(coverage.live);
  }, [coverage?.live]);

  // Before that first tick, fall back to server-supplied times, which are the
  // same on both sides of hydration.
  const liveEdge = liveT ?? coverage?.live ?? coverage?.t1 ?? null;

  const domain = useMemo<[number, number] | null>(() => {
    if (!coverage || coverage.t0 == null || coverage.t1 == null) return null;
    // Always run the axis out to live, so "the end" is the live edge rather
    // than the last recorded second.
    return [coverage.t0, Math.max(coverage.t1, liveEdge ?? coverage.t1)];
  }, [coverage, liveEdge]);

  const toFraction = useCallback(
    (t: number) => {
      if (!domain) return 1;
      const [a, b] = domain;
      return b <= a ? 1 : Math.min(1, Math.max(0, (t - a) / (b - a)));
    },
    [domain],
  );

  const toTime = useCallback(
    (fraction: number) => {
      if (!domain) return null;
      const [a, b] = domain;
      return a + (b - a) * Math.min(1, Math.max(0, fraction));
    },
    [domain],
  );

  /** Snap a raw time onto the nearest recorded day, so the playhead cannot
   *  land in a stretch nobody observed. */
  const snapToCoverage = useCallback(
    (t: number): number => {
      const days = coverage?.days ?? [];
      if (days.length === 0) return t;
      for (const d of days) if (t >= d.t0 && t <= d.t1) return t;
      let best = days[0].t0;
      let bestGap = Infinity;
      for (const d of days) {
        for (const edge of [d.t0, d.t1]) {
          const gap = Math.abs(edge - t);
          if (gap < bestGap) {
            bestGap = gap;
            best = edge;
          }
        }
      }
      return best;
    },
    [coverage],
  );

  const fromEvent = useCallback(
    (clientX: number): { t: number | null; atLiveEdge: boolean } => {
      const el = barRef.current;
      if (!el || !domain) return { t: null, atLiveEdge: true };
      const rect = el.getBoundingClientRect();
      const fraction = (clientX - rect.left) / rect.width;
      if (fraction >= 1 - SNAP_FRACTION) return { t: null, atLiveEdge: true };
      const raw = toTime(fraction);
      return { t: raw === null ? null : snapToCoverage(raw), atLiveEdge: false };
    },
    [domain, toTime, snapToCoverage],
  );

  // Pointer handling lives on window so a drag survives leaving the bar.
  useEffect(() => {
    if (!dragging) return;
    const move = (e: PointerEvent) => onScrub(fromEvent(e.clientX).t);
    const up = (e: PointerEvent) => {
      setDragging(false);
      onCommit(fromEvent(e.clientX).t);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
    };
  }, [dragging, fromEvent, onScrub, onCommit]);

  const onPointerDown = (e: React.PointerEvent) => {
    if (!domain) return;
    setDragging(true);
    onScrub(fromEvent(e.clientX).t);
  };

  const nudge = (deltaS: number) => {
    if (!domain) return;
    const base = playhead ?? domain[1];
    const next = Math.min(domain[1], Math.max(domain[0], base + deltaS));
    const snapped = next >= domain[1] ? null : snapToCoverage(next);
    onScrub(snapped);
    onCommit(snapped);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    const step = e.shiftKey ? 3600 : 300;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      nudge(-step);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      nudge(step);
    } else if (e.key === "End") {
      e.preventDefault();
      onScrub(null);
      onCommit(null);
    }
  };

  const isLive = playhead === null;
  const empty = !coverage || coverage.t0 == null || (coverage.days?.length ?? 0) === 0;
  const headFraction = isLive ? 1 : toFraction(playhead);

  return (
    <div className={`scrubber${dragging ? " dragging" : ""}`}>
      <div className="scrubber-head">
        <span className={`replay-chip${isLive ? " live" : ""}`}>
          {isLive ? "● LIVE" : "◀ REPLAY"}
        </span>
        <span className="scrubber-t">
          {playhead !== null ? clock(playhead) : liveEdge !== null ? clock(liveEdge) : "--"}
        </span>
        {!isLive && (
          <span className="scrubber-behind">
            {duration(liveEdge === null ? null : liveEdge - playhead)} behind live
          </span>
        )}
        {loading && <span className="scrubber-loading">rebuilding window…</span>}
        <span className="spacer" />
        {isDemo && (
          <span className="transport">
            <button
              className="transport-btn"
              onClick={() => onStepEvent?.(-1)}
              title="Previous day carrying a scenario"
            >
              ⏮
            </button>
            <button
              className={`transport-btn play${playing ? " on" : ""}`}
              onClick={onPlayToggle}
              title={playing ? "Pause" : "Play the day"}
            >
              {playing ? "⏸" : "▶"}
            </button>
            <button
              className="transport-btn"
              onClick={() => onStepEvent?.(1)}
              title="Next day carrying a scenario"
            >
              ⏭
            </button>
            {SPEEDS.map((x) => (
              <button
                key={x}
                className={`transport-btn rate${speed === x ? " on" : ""}`}
                onClick={() => onSpeed?.(x)}
                title={`${x}x — one day in ${Math.round(86400 / x)} s`}
              >
                {x}×
              </button>
            ))}
          </span>
        )}
        {!isLive && (
          <span className="scrubber-note" title="Verdicts are computed when a window is built, not per playhead step.">
            verdicts as at window end
          </span>
        )}
        <button
          className="scrubber-live-btn"
          disabled={isLive}
          onClick={() => {
            onScrub(null);
            onCommit(null);
          }}
        >
          {isDemo ? "Latest day" : "Return to live"}
        </button>
      </div>

      {empty ? (
        <div className="scrubber-empty">
          No recorded history yet — <code>maritime-sa record --for 30m</code> populates{" "}
          <code>{coverage?.store ?? "the replay store"}</code>. The scrubber shows only what
          this system actually heard.
        </div>
      ) : (
        <div
          className="scrubber-bar"
          ref={barRef}
          onPointerDown={onPointerDown}
          onKeyDown={onKeyDown}
          role="slider"
          tabIndex={0}
          aria-label="Replay time"
          aria-valuemin={domain?.[0]}
          aria-valuemax={domain?.[1]}
          aria-valuenow={playhead ?? domain?.[1]}
          aria-valuetext={isLive ? "Live" : clock(playhead)}
        >
          <div className="scrubber-track" />
          {/* recorded days: the only droppable regions */}
          {(coverage?.days ?? []).map((d) => {
            const left = toFraction(d.t0) * 100;
            const width = Math.max(0.4, (toFraction(d.t1) - toFraction(d.t0)) * 100);
            return (
              <div
                key={d.day}
                className="scrubber-span"
                style={{ left: `${left}%`, width: `${width}%` }}
                title={`${d.day} — ${d.positions.toLocaleString()} positions from ${d.mmsis} MMSIs`}
              />
            );
          })}
          {/* the fourteen days carrying a planted scenario. Ticks, not blocks:
              the day is already drawn as a span, and this says which of them
              is worth stopping on. Colour separates the cases meant to raise
              an alert from the ones meant to raise nothing. */}
          {(schedule?.days ?? [])
            .filter((d) => d.vignette)
            .map((d) => (
              <div
                key={d.date}
                className={`scrubber-tick${d.exculpatory ? " quiet" : ""}`}
                style={{ left: `${toFraction((d.t0 + d.t1) / 2) * 100}%` }}
                title={`${d.date} — ${d.title} (${d.exculpatory ? "expected: no alert" : d.expect})`}
              />
            ))}
          {/* the window currently loaded and scrubbable without a refetch */}
          {windowExtent && (
            <div
              className="scrubber-window"
              style={{
                left: `${toFraction(windowExtent[0]) * 100}%`,
                width: `${Math.max(
                  0.4,
                  (toFraction(windowExtent[1]) - toFraction(windowExtent[0])) * 100,
                )}%`,
              }}
              title="Loaded window — scrubbing inside this range is instant"
            />
          )}
          <div className="scrubber-liveedge" title="Live" />
          <div className="scrubber-handle" style={{ left: `${headFraction * 100}%` }} />
        </div>
      )}
    </div>
  );
}
