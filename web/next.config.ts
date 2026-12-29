import type { NextConfig } from "next";

const isDevelopment = process.env.NODE_ENV === "development";
const server = "http://localhost:8000";

/** The addresses that Django serves in the release. One page displays all cards. */
const rewrites = async () => [
  ...["/api/:path*", "/accounts/:path*/", "/join/:path*", "/static/:path*"].map((source) => ({ source, destination: server + source })),
  { source: "/card/:id", destination: "/card/" },
];

const config: NextConfig = {
  // Django delivers the finished files (server/fleet/views.py), so there is no server for Node.
  // The addresses of Django have no slash at the end, so the development server must not add one.
  ...(isDevelopment ? { rewrites, skipTrailingSlashRedirect: true } : { output: "export", assetPrefix: "/static/web" }),
  trailingSlash: true,
  images: { unoptimized: true },
  // Otherwise the development server writes its own files into the repository.
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default config;
