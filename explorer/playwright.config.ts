//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { defineConfig } from "@playwright/test";

// The built page (python/nbench/report/explorer.html) with each fixture's data in
// it, opened from a file as a report is.
export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/results",
  reporter: "list",
  use: { viewport: { width: 1400, height: 900 } },
});
