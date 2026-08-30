"use client";

import { useEffect, useRef } from "react";
import { cardPdfUrl } from "@/lib/api";
import type { At } from "@/lib/api";

/**
 * The evidence card, shown before it is sent.
 *
 * An escalation that lands in someone's Downloads folder unread is not a
 * review, so the console renders the PDF first and keeps saving it one click
 * away. The frame points at the same endpoint the download button does -- one
 * document, viewed and saved, rather than a preview that could differ from the
 * file that leaves the console.
 */
interface Props {
  /** Contact card mode. */
  contactId?: string;
  vesselName?: string | null;
  at?: At;
  /** Explicit document mode -- used by the forensic report. */
  viewUrl?: string;
  saveUrl?: string;
  heading?: string;
  onClose: () => void;
}

export default function CardViewer({
  contactId,
  vesselName,
  at = null,
  viewUrl: viewUrlProp,
  saveUrl: saveUrlProp,
  heading,
  onClose,
}: Props) {
  const closeRef = useRef<HTMLButtonElement>(null);

  // Escape closes; focus lands on the dialog so a keyboard user is not left
  // tabbing through the console underneath it.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    closeRef.current?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const viewUrl = viewUrlProp ?? cardPdfUrl(contactId as string, at);
  const saveUrl = saveUrlProp ?? cardPdfUrl(contactId as string, at, true);
  const label = heading ?? `Evidence card — ${vesselName || contactId}`;

  return (
    <div className="modal-backdrop" onClick={onClose} role="presentation">
      <div
        className="modal card-viewer"
        role="dialog"
        aria-modal="true"
        aria-label={label}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <div className="modal-title">
            {heading ? (
              <b>{heading}</b>
            ) : (
              <>
                Evidence card — <b>{vesselName || contactId}</b>
              </>
            )}
          </div>
          <div className="modal-actions">
            <a className="btn btn-primary" href={saveUrl} download>
              <DownloadIcon /> Download
            </a>
            <button ref={closeRef} className="btn" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>
        </div>
        {/* <object> rather than <iframe>: it renders the browser's own PDF
            viewer and gives a real fallback when one is not available, which
            <iframe> silently does not. */}
        <object className="modal-frame" data={viewUrl} type="application/pdf">
          <div className="modal-fallback">
            This browser will not display PDFs inline.
            <a className="btn" href={saveUrl} download>
              <DownloadIcon /> Download the card
            </a>
          </div>
        </object>
      </div>
    </div>
  );
}

function DownloadIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path
        d="M8 1v8m0 0L5 6m3 3 3-3M2 11v2a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2v-2"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** A page with a folded corner and "PDF" on it — the view affordance. */
export function PdfIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path
        d="M9.5 1.5H4a1.5 1.5 0 0 0-1.5 1.5v10A1.5 1.5 0 0 0 4 14.5h8a1.5 1.5 0 0 0 1.5-1.5V5.5z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path d="M9.5 1.5v4h4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
      <path d="M5.4 11.6V8.4h1.1a.9.9 0 0 1 0 1.8H5.4M9.2 11.6V8.4h.8a1.6 1.6 0 0 1 0 3.2z"
        fill="none" stroke="currentColor" strokeWidth="1.1" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
