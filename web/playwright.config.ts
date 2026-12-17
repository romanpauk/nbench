import { defineConfig } from "@playwright/test";

// The built page (python/nbench/report/explorer.html) with each fixture's data in
// it, opened from a file as a report is.
export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/results",
  reporter: "list",
  use: { viewport: { width: 1400, height: 900 } },
});
