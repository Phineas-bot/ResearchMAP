import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  build: {
    rolldownOptions: {
      output: {
        // Framework and UI libraries change less often than app code, so they get
        // their own long-lived chunks.
        codeSplitting: {
          groups: [
            {
              name: "framework",
              priority: 20,
              test: /[\\/]node_modules[\\/](react|react-dom|scheduler|react-router|react-router-dom|@tanstack)[\\/]/,
            },
            {
              name: "libraries",
              priority: 10,
              test: /[\\/]node_modules[\\/]/,
            },
          ],
        },
      },
    },
  },
  server: {
    port: 3000,
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    restoreMocks: true,
    // Design tests read stylesheets as text; other CSS stays out of jsdom.
    css: { include: [/\.css\?raw$/] },
  },
});
