import path from "node:path";
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        // Override with VITE_PROXY_TARGET for local dev / e2e
        // (e.g. VITE_PROXY_TARGET=http://localhost:8000 npm run dev).
        target: process.env.VITE_PROXY_TARGET || "http://157.15.203.104:8000",
        changeOrigin: true,
      },
    },
  },
});
