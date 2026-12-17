//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// Installs the built page as nbench's template (python/nbench/report/explorer.html),
// once it has each slot nbench fills exactly once.
import { readFileSync, writeFileSync } from "node:fs";

const page = readFileSync(new URL("../dist/index.html", import.meta.url), "utf8");
for (const slot of ["__NBENCH_TITLE__", "__NBENCH_DATA__"]) {
  const count = page.split(slot).length - 1;
  if (count !== 1) throw new Error(`the built page has ${slot} ${count} times, not once`);
}
if (/<script[^>]+src=|<link[^>]+href=/.test(page)) throw new Error("the built page loads a file: it must be one page");
const target = new URL("../../python/nbench/report/explorer.html", import.meta.url);
writeFileSync(target, page);
console.log(`${target.pathname}: ${page.length} bytes`);
