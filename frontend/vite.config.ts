/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the API runs on :8000 (`lumina serve`); Vite forwards /api to it.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": process.env.LUMINA_API_URL ?? "http://localhost:8000" },
  },
  test: {
    environment: "jsdom",
    css: { include: [/styles\.css\?raw/] }, // otherwise a test that reads the rules gets an empty text
  },
});
