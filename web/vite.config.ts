import { defineConfig } from "vitest/config";
import preact from "@preact/preset-vite";
import { viteSingleFile } from "vite-plugin-singlefile";

// One self-contained HTML file: nbench fills its two slots (__NBENCH_TITLE__,
// __NBENCH_DATA__) with a report's packed dataset. The fixtures in public/
// serve the dev server only.
export default defineConfig({
  plugins: [preact(), viteSingleFile()],
  build: { outDir: "dist", emptyOutDir: true, copyPublicDir: false },
  test: { environment: "node", include: ["test/**/*.test.ts"] },
});
