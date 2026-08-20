import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Emit `.next/standalone` (server.js + only the traced node_modules files)
  // so the Cloud Run image (infra/deploy/Dockerfile.web) does not have to ship
  // the full dependency tree. `public/` and `.next/static` are NOT copied into
  // the standalone folder by the build — the Dockerfile copies them next to
  // server.js, which then serves them (see next.config `output` docs).
  output: "standalone",
};

export default nextConfig;
