import type { NextConfig } from "next";

// The repo root has an unrelated lockfile; pin the root so standalone output is flat.
const root = import.meta.dirname;

const nextConfig: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: root,
  turbopack: { root },
};

export default nextConfig;
