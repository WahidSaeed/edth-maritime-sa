import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Maritime SA — Greater Odesa approaches",
  description:
    "Watch and forensic console for the maritime_sa pipeline. Classifies and prioritises only; no engagement surface.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div id="root-shell">{children}</div>
      </body>
    </html>
  );
}
