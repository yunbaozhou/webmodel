import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The console is served by the webmodel service at /admin; the build goes into the Python package.
export default defineConfig({
  plugins: [react()],
  base: "/admin/",
  build: { outDir: "../webmodel/console", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 900 },
  server: { proxy: { "/v1": "http://127.0.0.1:8800", "/health": "http://127.0.0.1:8800" } },
});
