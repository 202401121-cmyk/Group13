import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.{test,spec}.{ts,tsx}"],
    // US-32 (D-96, P-59): line and branch coverage of the app's own code. Only generated files are left out (with the
    // tests and their helpers, which are not app code). No threshold yet: S6-5 sets it.
    coverage: {
      provider: "v8",
      reporter: ["text", "json-summary"],
      include: ["src/**/*.{ts,tsx}"],
      exclude: [
        "src/routeTree.gen.ts",
        "src/types/contracts/**",
        "src/**/*.d.ts",
        "src/**/*.{test,spec}.{ts,tsx}",
        "src/test/**",
      ],
    },
  },
  resolve: {
    alias: {
      "@contracts": path.resolve(__dirname, "../shared/contracts"),
      "@": path.resolve(__dirname, "./src"),
    },
  },
});
