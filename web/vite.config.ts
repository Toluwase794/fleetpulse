import { defineConfig } from "vite";

const proxy = { "/api": { target: "http://127.0.0.1:8000", rewrite: (path: string) => path.replace(/^\/api/, "") } };

export default defineConfig(({ mode }) => ({
  base: mode === "demo" ? "./" : "/",
  server: { proxy },
  preview: { proxy },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react";
          if (id.includes("/node_modules/recharts/")) return "charts";
        },
      },
    },
  },
}));
