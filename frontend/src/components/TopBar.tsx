"use client";

import { clock } from "@/lib/format";
import type { WatchScene } from "@/lib/types";

export default function TopBar({
  scene,
  onRefresh,
}: {
  scene: WatchScene | null;
  onRefresh: () => void;
}) {
  return (
    <div className="topbar">
      <h1>MARITIME SA</h1>
      <span className="aoi">{scene?.aoi ?? "Greater Odesa approaches"}</span>
      {scene && (
        <>
          <span className="stat">
            now <b>{clock(scene.now)}</b>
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
      <span className="chip warn">classifies &amp; prioritises · no engagement surface</span>
      <button onClick={onRefresh}>Refresh</button>
    </div>
  );
}
