//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { render } from "preact";
import { unpack } from "./data/load";
import { Model } from "./data/model";
import { App } from "./ui/app";
import "./styles.css";

/** The data nbench put into the page, or, under the dev server, a fixture
 *  (?fixture=nalloc reads public/fixtures/nalloc.b64). */
async function packed(): Promise<string> {
  const text = document.getElementById("nbench-data")?.textContent?.trim() ?? "";
  if (text && !text.startsWith("__")) return text;
  const name = new URLSearchParams(location.search).get("fixture") || "example";
  const response = await fetch(`${import.meta.env.BASE_URL}fixtures/${name}.b64`);
  return response.text();
}

async function start() {
  const root = document.getElementById("app")!;
  try {
    const m = new Model(await unpack(await packed()));
    render(<App m={m} />, root);
  } catch (e) {
    root.innerHTML = `<p class="warn">The results cannot be read: ${String(e).replace(/</g, "&lt;")}</p>`;
  }
}

start();
