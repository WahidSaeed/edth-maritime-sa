/**
 * The frontend never talks to the FastAPI backend directly from the browser
 * (keeps CORS and API-host config in one place). Everything under /backend/*
 * is proxied by the route handler in src/app/backend/[...path]/route.ts,
 * which reads MARITIME_API_URL per request. A `rewrites()` entry cannot do
 * that job: its destination is resolved at build time and frozen into the
 * standalone output, so the container would ignore MARITIME_API_URL.
 */

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Self-contained server bundle for the Docker image (frontend/Dockerfile).
  output: "standalone",
};

export default nextConfig;
