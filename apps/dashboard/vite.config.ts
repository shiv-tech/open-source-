import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8765",
      "/ws": { target: "ws://127.0.0.1:8765", ws: true },
    },
  },
  build: {
    outDir: "../../src/sensorflow/web",
    emptyOutDir: true,
    // The packaged dashboard's same-origin policy blocks data URLs for fonts.
    assetsInlineLimit: (file) => (file.endsWith(".woff2") ? false : undefined),
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: "charts", test: /node_modules\/echarts/ },
            { name: "canvas", test: /node_modules\/zrender/, priority: 10 },
          ],
        },
      },
    },
    license: { fileName: "third-party-licenses.txt" },
  },
  test: { environment: "jsdom", include: ["src/**/*.test.ts*"] },
});
