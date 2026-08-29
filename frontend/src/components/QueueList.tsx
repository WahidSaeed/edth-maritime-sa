"use client";

import type { Contact, QueueItem, WatchScene } from "@/lib/types";
import { STATUS_COLOR, contactColorKey, INDICATOR_LABEL } from "@/lib/layers";
import { actionLabel, duration, pct } from "@/lib/format";

function Row({
  item,
  contact,
  selected,
  onSelect,
}: {
  item: QueueItem;
  contact: Contact | undefined;
  selected: boolean;
  onSelect: (id: string) => void;
}) {
  const colorKey = contact ? contactColorKey(contact) : "none";
  return (
    <div
      className={`qrow ${selected ? "selected" : ""}`}
      onClick={() => onSelect(item.contact_id)}
    >
      <div className="rank">{item.rank || "·"}</div>
      <div>
        <div className="name">
          <span className="dot" style={{ background: STATUS_COLOR[colorKey] }} />
          {contact?.name || item.contact_id}
        </div>
        <div className="sub">
          {item.time_critical && (
            <span className="badge crit">
              T-{duration(item.seconds_to_deadline)}
              {!item.action_feasible && " · infeasible"}
            </span>
          )}
          {item.abstain && <span className="badge abstain">abstain</span>}
          {item.indicator_kinds.map((k) => (
            <span className="badge" key={k}>
              {INDICATOR_LABEL[k] ?? k}
            </span>
          ))}
        </div>
      </div>
      <div className="right">
        <div>{actionLabel(item.recommended_action)}</div>
        <div>
          P {pct(item.p_threat)} · {item.posterior_db >= 0 ? "+" : ""}
          {item.posterior_db.toFixed(1)} dB
        </div>
      </div>
    </div>
  );
}

export default function QueueList({
  scene,
  selectedId,
  onSelect,
}: {
  scene: WatchScene;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const byId = new Map(scene.contacts.map((c) => [c.contact_id, c]));
  const section = (title: string, items: QueueItem[], note?: string) =>
    items.length > 0 && (
      <div key={title}>
        <div className="section-title">
          {title} ({items.length})
        </div>
        {note && (
          <div style={{ color: "var(--muted)", fontSize: 11, margin: "0 4px 6px" }}>{note}</div>
        )}
        {items.map((it) => (
          <Row
            key={it.contact_id}
            item={it}
            contact={byId.get(it.contact_id)}
            selected={selectedId === it.contact_id}
            onSelect={onSelect}
          />
        ))}
      </div>
    );

  return (
    <>
      {section("Dispatch queue", scene.queue, "Needs a scarce asset or an analyst. Deadline-ordered.")}
      {section(
        "Monitoring",
        scene.monitoring,
        "Watch only — includes contacts the system deliberately chose not to alert on.",
      )}
      {section("Suppressed", scene.suppressed, "Feasibility-gated or restrained.")}
    </>
  );
}
