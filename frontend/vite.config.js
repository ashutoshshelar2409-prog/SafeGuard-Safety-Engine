import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

if (process.env.VERCEL && !/^https:\/\/(?!localhost\b|127\.)([^/]+)/i.test(process.env.VITE_API_BASE || "")) {
  throw new Error("Set VITE_API_BASE to the public Render HTTPS URL before building on Vercel.");
}

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: process.env.VERCEL ? "dist" : "../web",
    emptyOutDir: true,
  },
});
