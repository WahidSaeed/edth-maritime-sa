"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  getInterferenceField,
  getReplayCoverage,
  getSceneGeo,
  getTracks,
  getWatchScene,
} from "@/lib/api";
import type { ReplayCoverage, SceneGeo, TracksGeo, WatchScene } from "@/lib/types";
import type { FeatureCollection } from "geojson";

// How often the live view refetches. The seeded scenario is static, so this
// only matters when the backend is on a real feed -- but the scrubber needs
// live to actually mean live, otherwise "return to live" lands on whatever
// the window happened to be at page load.
const LIVE_REFRESH_MS = 30_000;

interface State {
  scene: WatchScene | null;
  geo: SceneGeo | null;
  interference: FeatureCollection | null;
  tracks: TracksGeo | null;
  error: string | null;
  loading: boolean;
}

const INITIAL: State = {
  scene: null,
  geo: null,
  interference: null,
  tracks: null,
  error: null,
  loading: true,
};

/**
 * Loads one window of scene state.
 *
 * `at` names the instant to load: null for live (or the configured scene),
 * an epoch second for an archived window ending there. Every request in a
 * load carries the same `at`, so the map, the queue and the tracks always
 * describe one instant -- a map at one time beside a verdict from another is
 * worse than either alone.
 *
 * Note that changing `at` is a real refetch (~1 s of server work). The
 * scrubber does not call this per drag step; it moves a playhead through the
 * `tracks` this returns and only reloads when the operator leaves the window.
 */
export function useWatchScene(at: number | null) {
  const [state, setState] = useState<State>(INITIAL);
  const [coverage, setCoverage] = useState<ReplayCoverage | null>(null);
  // Guards against an earlier slow request landing after a later one.
  const reqRef = useRef(0);

  const load = useCallback(async (when: number | null) => {
    const req = ++reqRef.current;
    setState((s) => ({ ...s, loading: true }));
    try {
      const [scene, geo, interference, tracks] = await Promise.all([
        getWatchScene(when),
        getSceneGeo(when),
        getInterferenceField(when),
        getTracks(when),
      ]);
      if (req !== reqRef.current) return; // superseded
      setState({ scene, geo, interference, tracks, error: null, loading: false });
    } catch (e) {
      if (req !== reqRef.current) return;
      setState((s) => ({ ...s, error: (e as Error).message, loading: false }));
    }
  }, []);

  const refresh = useCallback(() => load(at), [load, at]);

  useEffect(() => {
    load(at);
  }, [load, at]);

  // Poll only while live. An archived window does not change, so polling one
  // would just rebuild the same scene every 30 s.
  useEffect(() => {
    if (at !== null) return;
    const id = setInterval(() => load(null), LIVE_REFRESH_MS);
    return () => clearInterval(id);
  }, [at, load]);

  useEffect(() => {
    let alive = true;
    getReplayCoverage()
      .then((c) => alive && setCoverage(c))
      .catch(() => alive && setCoverage(null));
    return () => {
      alive = false;
    };
  }, [state.scene]);

  return { ...state, coverage, refresh };
}
