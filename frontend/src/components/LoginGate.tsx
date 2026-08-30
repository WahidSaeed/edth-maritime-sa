"use client";

import { useState, type ReactNode } from "react";

/**
 * A theatrical login screen laid over the console. Purely presentational --
 * there is no auth here; "Sign in" just slides the curtain up and reveals the
 * application underneath. No fields, no card -- just the application mark, its
 * title and a single button on a solid ground.
 */
export default function LoginGate({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);

  return (
    <>
      {children}
      <div className={`login-gate${open ? " login-gate--open" : ""}`} aria-hidden={open}>
        <div className="login-card">
          <svg
            className="login-icon"
            viewBox="0 0 48 48"
            role="img"
            aria-label="Maritime SA"
          >
            <circle cx="24" cy="24" r="21" fill="none" stroke="currentColor" strokeWidth="2" />
            <path d="M24 3v42M3 24h42" stroke="currentColor" strokeWidth="1" opacity="0.4" />
            <path
              d="M12 30h24l-3 6H15zM24 8l7 20H17z"
              fill="currentColor"
            />
          </svg>
          <div className="login-brand">Maritime SA</div>
          <button
            type="button"
            className="login-btn"
            onClick={() => setOpen(true)}
          >
            Sign in
          </button>
        </div>
      </div>
    </>
  );
}
