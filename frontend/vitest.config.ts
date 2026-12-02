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
    // tests and their helpers, which are not app code). The thresholds (S6-5, D-106): every line and statement; branches
    // and functions at what was measured with the reasoned "v8 ignore ... -- unreachable:" hints in place, rounded down
    // (1,908 of 1,912 functions: four empty error handlers that no test calls). The hints are listed, with their
    // reasons, in docs/testing/coverage-exclusions.md.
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
      thresholds: {
        lines: 100,
        statements: 100,
        branches: 100,
        functions: 99.79,
      },
    },
  },
  resolve: {
    alias: {
      "@contracts": path.resolve(__dirname, "../shared/contracts"),
      "@": path.resolve(__dirname, "./src"),
    },
  },
});
