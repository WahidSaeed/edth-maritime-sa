"use client";

import { useCallback, useEffect, useState } from "react";
import { getSceneGeo, getWatchScene, getInterferenceField } from "@/lib/api";
import type { SceneGeo, WatchScene } from "@/lib/types";
import type { FeatureCollection } from "geojson";

// The seeded scenario is static, so there is nothing to poll for; a manual
// refresh is enough. Set to a positive ms value to model a live feed.
const REFRESH_MS = 0;

interface State {
  scene: WatchScene | null;
  geo: SceneGeo | null;
  interference: FeatureCollection | null;
  error: string | null;
  loading: boolean;
}

export function useWatchScene() {
  const [state, setState] = useState<State>({
    scene: null,
    geo: null,
    interference: null,
    error: null,
    loading: true,
  });

  const refresh = useCallback(async () => {
    try {
      const [scene, geo, interference] = await Promise.all([
        getWatchScene(),
        getSceneGeo(),
        getInterferenceField(),
      ]);
      setState({ scene, geo, interference, error: null, loading: false });
    } catch (e) {
      setState((s) => ({ ...s, error: (e as Error).message, loading: false }));
    }
  }, []);

  useEffect(() => {
    refresh();
    if (REFRESH_MS > 0) {
      const id = setInterval(refresh, REFRESH_MS);
      return () => clearInterval(id);
    }
  }, [refresh]);

  return { ...state, refresh };
}
