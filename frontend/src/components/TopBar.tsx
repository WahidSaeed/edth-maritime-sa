"use client";

import { clock } from "@/lib/format";
import type { WatchScene } from "@/lib/types";

export default function TopBar({
  scene,
  onRefresh,
  playhead,
}: {
  scene: WatchScene | null;
  onRefresh: () => void;
  /** Non-null while replaying: "now" on screen is not wall-clock now. */
  playhead?: number | null;
}) {
  const replaying = playhead != null;
  return (
    <div className="topbar">
      <h1>MARITIME SA</h1>
      <span className="aoi">{scene?.aoi ?? "Black Sea"}</span>
      {scene && (
        <>
          <span className="stat">
            {replaying ? "replay" : "now"} <b>{clock(replaying ? playhead! : scene.now)}</b>
          </span>
          <span className="stat">
            <b>{scene.contacts.length}</b> contacts
          </span>
          <span className="stat">
            <b>{scene.queue.length}</b> in queue · <b>{scene.monitoring.length}</b> monitoring
          </span>
        </>
      )}
      <span className="spacer" />
      {replaying && <span className="chip replay">replay — not a live picture</span>}
      <span className="chip warn">classifies &amp; prioritises · no engagement surface</span>
      <button onClick={onRefresh}>Refresh</button>
    </div>
  );
}
