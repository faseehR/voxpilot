import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: false, // avoid double-mounting the live audio session in dev
};

export default nextConfig;
