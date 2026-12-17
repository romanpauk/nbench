//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";

const TEMPLATE = new URL("../../python/nbench/report/explorer.html", import.meta.url);
const FIXTURES = new URL("../public/fixtures/", import.meta.url);
const SCREENS = new URL("./screens/", import.meta.url);
mkdirSync(SCREENS, { recursive: true });

/** A page as nbench writes it: the template with a fixture's data. */
function page(name: string): string {
  const html = readFileSync(TEMPLATE, "utf8").replace("__NBENCH_TITLE__", `${name} bench`)
    .replace("__NBENCH_DATA__", readFileSync(new URL(`${name}.b64`, FIXTURES), "utf8"));
  const out = new URL(`./pages/${name}.html`, import.meta.url);
  mkdirSync(new URL("./pages/", import.meta.url), { recursive: true });
  writeFileSync(out, html);
  return out.href;
}

async function shot(p: Page, name: string) {
  await p.screenshot({ path: new URL(`${name}.png`, SCREENS).pathname, fullPage: true });
}

for (const name of readdirSync(FIXTURES).filter(f => f.endsWith(".b64")).map(f => f.replace(/\.b64$/, ""))) {
  test(`${name}: every view renders`, async ({ page: p }) => {
    const errors: string[] = [];
    p.on("pageerror", e => errors.push(String(e)));
    p.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    await p.goto(page(name));
    await expect(p.locator("main .panel").first()).toBeVisible();
    await shot(p, `${name}-1-overview`);

    await p.getByRole("tab", { name: "Cases" }).click();
    await expect(p.locator("nav.nav")).toBeVisible();
    await shot(p, `${name}-2-suite`);
    const first = p.locator("nav.nav button.case").first();
    await first.click();
    await expect(p.locator("table.metrics")).toBeVisible();
    await shot(p, `${name}-3-case`);
    // every number as its value, relative, or both
    const values = p.getByRole("group", { name: "Values" });
    if (await p.locator("table.metrics th.variant").count() > 1) {
      await expect(p.locator("table.metrics td.both").first()).toBeVisible();
      await expect(p.locator("table.metrics td.ref.both .r").first()).toHaveText("1×");
      await values.getByRole("button", { name: "Relative" }).click();
      await expect(p.locator("table.metrics td.both")).toHaveCount(0);
      await expect(p.locator("table.metrics td.num", { hasText: "×" }).first()).toBeVisible();
      // the reference is 1×, its value on hover
      await expect(p.locator("table.metrics td.ref").first()).toHaveText("1×");
      await shot(p, `${name}-3-case-relative`);
      await values.getByRole("button", { name: "Both" }).click();
    }
    const plot = p.locator(".panel .plot svg").first();
    if (await plot.count()) {
      await plot.scrollIntoViewIfNeeded();
      const box = (await plot.boundingBox())!;
      await p.mouse.click(box.x + box.width * 0.9, box.y + box.height / 2);
      // the point's detail: what changed from the run before, and why
      await expect(p.locator(".verdict").or(p.getByText("The first run of this case"))).toBeVisible();
      await shot(p, `${name}-4-point`);
    }
    // j moves to the next case
    await p.keyboard.press("j");
    await expect(p.locator('nav.nav button.case[aria-current="true"]')).toHaveCount(1);

    await p.getByRole("tab", { name: "Compare" }).click();
    await shot(p, `${name}-5-compare`);
    await p.getByRole("tab", { name: "Runs" }).click();
    await shot(p, `${name}-6-runs`);
    // back returns to where it was
    await p.goBack();
    await expect(p.getByRole("tab", { name: "Compare" })).toHaveAttribute("aria-selected", "true");
    expect(errors).toEqual([]);
  });
}

test("dark mode", async ({ browser }) => {
  const context = await browser.newContext({ colorScheme: "dark", viewport: { width: 1400, height: 900 } });
  const p = await context.newPage();
  await p.goto(page("example") + "#tab=cases&suite=cases&case=hash");
  await expect(p.locator("table.metrics")).toBeVisible();
  await shot(p, "example-dark-case");
  await context.close();
});

test("the case table keeps its columns from case to case", async ({ page: p }) => {
  await p.goto(page("nalloc") + "#tab=cases");
  const cases = p.locator("nav.nav button.case");
  const columns = async () => (await p.locator("table.metrics thead th").evaluateAll(ths => ths.map(th => Math.round(th.getBoundingClientRect().left))));
  await cases.nth(0).click();
  await expect(p.locator("table.metrics")).toBeVisible();
  const before = await columns();
  for (const i of [1, 2, 3]) {
    await cases.nth(i).click();
    await expect(cases.nth(i)).toHaveAttribute("aria-current", "true");
    expect(await columns()).toEqual(before);
  }
});

test("a variant's column sorts by its ratio to the reference", async ({ page: p }) => {
  await p.goto(page("nalloc") + "#tab=cases&suite=allocation");
  const ratios = async () => (await p.locator("main table tbody tr:not(.gm) td:nth-child(3) .r").allTextContents()).map(x => parseFloat(x));
  const head = p.locator("main table thead th", { hasText: "glibc" });
  await head.click();
  await expect(head).toHaveAttribute("aria-sort", "ascending");
  const up = await ratios();
  expect(up.length).toBeGreaterThan(3);
  expect(up).toEqual([...up].sort((a, b) => a - b));
  await head.click();
  await expect(head).toHaveAttribute("aria-sort", "descending");
  const down = await ratios();
  expect(down).toEqual([...down].sort((a, b) => b - a));
  // showing values alone, still by the ratio (in each cell's hover text)
  await p.getByRole("group", { name: "Values" }).getByRole("button", { name: "Absolute" }).click();
  await expect(head).toHaveAttribute("aria-sort", "descending");
  const shown = (await p.locator("main table tbody tr:not(.gm) td:nth-child(3)").evaluateAll(tds => tds.map(td => td.getAttribute("title") ?? ""))).map(x => parseFloat(x));
  expect(shown).toEqual(down);
  const values = (await p.locator("main table tbody tr:not(.gm) td:nth-child(3)").allTextContents()).map(x => parseFloat(x.replace(/,/g, "")));
  expect(values).not.toEqual([...values].sort((a, b) => b - a));
});

test("back and forward go through what was clicked", async ({ page: p }) => {
  await p.goto(page("nalloc") + "#tab=cases&suite=allocation");
  const head = p.locator("main table thead th", { hasText: "glibc" });
  await head.click();
  await expect(head).toHaveAttribute("aria-sort", "ascending");
  await p.locator("nav.nav button.case").nth(1).click();
  const metric = p.locator("table.metrics tbody tr.click").nth(2);
  await metric.click();
  await expect(metric).toHaveClass(/\bon\b/);
  await p.getByRole("group", { name: "Values" }).getByRole("button", { name: "Absolute" }).click();
  await p.getByRole("tab", { name: "Compare" }).click();
  await p.goBack();
  await p.goBack();
  await expect(p.getByRole("group", { name: "Values" }).getByRole("button", { name: "Absolute" })).not.toHaveAttribute("aria-pressed", "true");
  await expect(metric).toHaveClass(/\bon\b/);
  await p.goBack();
  await expect(metric).not.toHaveClass(/\bon\b/);
  await p.goBack();
  await expect(p.locator("table.metrics")).toHaveCount(0);
  await expect(head).toHaveAttribute("aria-sort", "ascending");
  await p.goBack();
  await expect(head).not.toHaveAttribute("aria-sort", /./);
  await p.goForward();
  await expect(head).toHaveAttribute("aria-sort", "ascending");
});

test("typing a filter is one entry", async ({ page: p }) => {
  await p.goto(page("nalloc") + "#tab=cases");
  await p.goto(page("nalloc") + "#tab=cases&suite=allocation");
  await p.locator("#filter").pressSequentially("thread");
  await expect(p.locator("#filter")).toHaveValue("thread");
  await p.goBack();
  await expect(p.locator("#filter")).toHaveValue("");
  expect(new URL(p.url()).hash).toContain("suite=allocation");
});

test("a commit links to its page in the repository", async ({ page: p }) => {
  await p.goto(page("example") + "#tab=runs");
  const link = p.locator("main table a.commit").first();
  await expect(link).toHaveAttribute("href", /^https:\/\/github\.com\/example\/project\/commit\/[0-9a-f]+$/);
  await expect(link).toHaveAttribute("target", "_blank");
  // following it does not choose the run of its row
  const before = p.url();
  await link.click({ modifiers: ["ControlOrMeta"] });
  expect(p.url()).toBe(before);
  // run labels link the commit too
  await p.goto(page("example") + "#tab=overview");
  await expect(p.locator(".panel h2 a.commit").first()).toBeVisible();
});

test("compare keeps its columns when the baseline changes", async ({ page: p }) => {
  await p.goto(page("nalloc") + "#tab=compare&suite=threads");
  const table = p.locator("main table.metrics");
  await expect(table).toBeVisible();
  const columns = async () => table.locator("thead th").evaluateAll(ths => ths.map(th => {
    const r = th.getBoundingClientRect();
    return [Math.round(r.left), Math.round(r.width), Math.round(r.height)];
  }));
  const before = await columns();
  const options = await p.locator("#base option").evaluateAll(os => os.map(o => (o as HTMLOptionElement).value));
  for (const value of options.slice(1)) {
    await p.locator("#base").selectOption(value);
    await expect(table.locator("thead th").filter({ hasText: "baseline, 1×" })).toContainText(value);
    expect(await columns()).toEqual(before);
  }
});

test("a table of one metric names its unit in the columns", async ({ page: p }) => {
  await p.goto(page("dingo") + "#tab=cases&suite=footprint&metric=memory");
  const table = p.locator("main table").first();
  await expect(table).toBeVisible();
  const under = await table.locator("thead th .under").allTextContents();
  expect(under.length).toBeGreaterThan(1);
  expect(new Set(under)).toEqual(new Set(["MiB"]));
  // and no number written in the exponent form
  expect(await table.locator("tbody").textContent()).not.toMatch(/\de\d/);
  await p.goto(page("dingo") + "#tab=compare&suite=footprint&metric=memory");
  await expect(p.locator("main table.metrics thead th .under").first()).toContainText("MiB · ");
});
