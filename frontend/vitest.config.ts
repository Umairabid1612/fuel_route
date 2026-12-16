import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const root = path.resolve(import.meta.dirname, "..");

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": path.resolve(import.meta.dirname, "src") },
  },
  server: {
    fs: { allow: [root] },
  },
  test: {
    environment: "jsdom",
    setupFiles: [path.resolve(root, "tests/frontend/setup.ts")],
    include: [path.resolve(root, "tests/frontend/**/*.test.{ts,tsx}")],
  },
});
