/**
 * The frontend never talks to the FastAPI backend directly from the browser
 * (keeps CORS and API-host config in one place). Everything under /backend/*
 * is proxied to the Python service. Point MARITIME_API_URL at it; the
 * default matches `maritime-sa serve`.
 */
const API_URL = process.env.MARITIME_API_URL || "http://127.0.0.1:8000";

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Self-contained server bundle for the Docker image (frontend/Dockerfile).
  output: "standalone",
  async rewrites() {
    return [{ source: "/backend/:path*", destination: `${API_URL}/:path*` }];
  },
};

export default nextConfig;
