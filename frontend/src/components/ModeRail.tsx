"use client";

/**
 * The mode rail: Watch and Forensic, and the panel's collapse control in one.
 *
 * Clicking the *other* mode switches to it (opening the panel if it was shut);
 * clicking the mode you are already in collapses the panel and hands its 400px
 * back to the map. That double duty is deliberate -- a separate collapse
 * button would spend rail width on a control the icons already imply, and an
 * operator who wants more chart is usually done reading the queue anyway.
 *
 * The rail itself never collapses, so the way back is always on screen.
 */
export type Mode = "watch" | "forensic";

interface Props {
  mode: Mode;
  open: boolean;
  onSelect: (m: Mode) => void;
}

const ITEMS: { id: Mode; label: string; hint: string }[] = [
  { id: "watch", label: "Watch", hint: "Ranked contacts of concern" },
  { id: "forensic", label: "Forensic", hint: "Incident package and reports" },
];

export default function ModeRail({ mode, open, onSelect }: Props) {
  return (
    <nav className="rail" aria-label="Console mode">
      {ITEMS.map((it) => {
        const active = mode === it.id && open;
        return (
          <button
            key={it.id}
            className={`rail-btn${active ? " active" : ""}`}
            aria-pressed={active}
            aria-label={
              active ? `${it.label} — click to collapse the panel` : `${it.label}: ${it.hint}`
            }
            title={active ? `${it.label} — click to collapse` : `${it.label} — ${it.hint}`}
            onClick={() => onSelect(it.id)}
          >
            {it.id === "watch" ? <WatchIcon /> : <ForensicIcon />}
          </button>
        );
      })}
      <div className="rail-spacer" />
      <div className="rail-hint" aria-hidden="true">
        {open ? "«" : "»"}
      </div>
    </nav>
  );
}

/** Concentric sweep — the watch picture. */
function WatchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true" focusable="false">
      <circle cx="10" cy="10" r="7.2" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="10" cy="10" r="3.4" fill="none" stroke="currentColor" strokeWidth="1.2" opacity=".7" />
      <path d="M10 10 L15 5.6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="10" cy="10" r="1.2" fill="currentColor" />
    </svg>
  );
}

/** Document under a lens — the after-the-fact record. */
function ForensicIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true" focusable="false">
      <path
        d="M5 2.6h6l3.4 3.4V15a1.6 1.6 0 0 1-1.6 1.6H5A1.6 1.6 0 0 1 3.4 15V4.2A1.6 1.6 0 0 1 5 2.6z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path d="M11 2.6V6h3.4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
      <circle cx="9.4" cy="10.6" r="2.6" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d="M11.4 12.6 L13.6 14.8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}
