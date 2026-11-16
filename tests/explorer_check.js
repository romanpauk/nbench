// Drives an explorer page (report.html or explorer.html) against a small DOM
// stand-in: every tab, every compare dimension and mode, every trend line
// dimension and mode, a row opened; checks that nothing throws and the
// markup is balanced.
//   node tests/explorer_check.js PAGE.html
"use strict";
const fs = require("fs");
const vm = require("vm");

const page = fs.readFileSync(process.argv[2], "utf8");
const script = page.match(/<script>([\s\S]*)<\/script>/)[1];

const elements = {};
function element(id) {
  return elements[id] || (elements[id] = {
    id, innerHTML: "", textContent: "", value: "", checked: false, hidden: false,
    clientWidth: 900, attrs: {}, listeners: {}, style: {},
    parentElement: { hidden: false },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener(kind, fn) { this.listeners[kind] = fn; },
  });
}
let failures = 0;
const context = {
  document: { getElementById: element },
  window: { addEventListener() {} },
  location: { hash: "" }, history: { replaceState() {} },
  atob, Blob, Response, DecompressionStream, Uint8Array, URLSearchParams,
  setTimeout, clearTimeout, console,
};
vm.createContext(context);
process.on("unhandledRejection", e => { console.log("error:", e); process.exit(1); });

function balanced(html, tag) {
  const open = (html.match(new RegExp(`<${tag}[\\s>]`, "g")) || []).length;
  const close = (html.match(new RegExp(`</${tag}>`, "g")) || []).length;
  return open === close;
}
let views = 0;
function check(label) {
  const html = element("main").innerHTML;
  views++;
  for (const tag of ["table", "tbody", "thead", "tr", "div", "section", "svg"]) {
    if (!balanced(html, tag)) { console.log(`${label}: unbalanced <${tag}>`); failures++; }
  }
  if (html.length < 40) { console.log(`${label}: empty`); failures++; }
}
const tabs = () => [...element("tabs").innerHTML.matchAll(/data-tab="([^"]+)"/g)].map(m => m[1]);
const values = (html, id) => {
  const select = html.match(new RegExp(`<select id="${id}">([\\s\\S]*?)</select>`));
  return select ? [...select[1].matchAll(/<option[^>]*>([^<]*)</g)].map(m => m[1].replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")) : [];
};
const change = (id, value) => element("main").listeners.change({ target: { id, value } });
const press = data => element("main").listeners.click({ target: { closest: sel => sel === "button" ? { dataset: data } : null } });
const tab = t => element("tabs").onclick({ target: { dataset: { tab: t } } });

(async () => {
  vm.runInContext(script, context);
  for (let i = 0; i < 300 && !element("main").innerHTML; i++) await new Promise(r => setTimeout(r, 10));
  if (element("main").innerHTML.includes("cannot unpack")) { console.log(element("main").innerHTML); process.exit(1); }
  const suites = [...element("suite").innerHTML.matchAll(/value="([^"]*)"/g)].map(m => m[1].replace(/&amp;/g, "&"));
  for (const s of suites) {
    element("suite").onchange({ target: { value: s } });
    for (const t of tabs()) {
      tab(t);
      check(`${s} ${t}`);
      if (t === "overview") {
        for (const mode of ["abs", "rel"]) { press({ mode }); check(`${s} overview ${mode}`); }
        const row = element("main").innerHTML.match(/<tr class="click case[^"]*" data-case="([^"]+)"/);
        if (row) {
          const name = row[1].replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
          element("main").listeners.click({ target: { closest: sel => sel === "tr[data-case]" ? { dataset: { case: name }, classList: { contains: c => c === "case" } } : null } });
          if (!element("main").innerHTML.includes('class="detail"')) { console.log(`${s}: a row does not open`); failures++; }
          check(`${s} overview detail`);
        }
      }
      if (t === "compare") {
        for (const dim of values(element("main").innerHTML, "dim")) {
          change("dim", dim);
          for (const base of values(element("main").innerHTML, "base").slice(0, 2)) {
            change("base", base);
            for (const cmode of ["abs", "base", "norm"]) { press({ cmode }); check(`${s} compare ${dim} ${base} ${cmode}`); }
          }
          const chip = element("main").innerHTML.match(/data-match="([^"]+)"/);
          if (chip) { press({ match: chip[1] }); check(`${s} compare ${dim} without ${chip[1]}`); press({ match: chip[1] }); }
        }
      }
      if (t === "trend") {
        for (const axis of values(element("main").innerHTML, "along")) {
          const value = axis === "the runs" ? "runs" : axis.replace(/^case /, "");
          change("along", value);
          check(`${s} trend along ${value}`);
          for (const fix of values(element("main").innerHTML, "fix").slice(0, 3)) { change("fix", fix === "every case" ? "" : fix); check(`${s} trend along ${value} of ${fix}`); }
        }
        change("along", "runs");
        for (const by of values(element("main").innerHTML, "by")) {
          change("by", by);
          for (const tmode of ["abs", "rel"]) { press({ tmode }); check(`${s} trend ${by} ${tmode}`); }
          if (!element("main").innerHTML.includes("<svg") && !element("main").innerHTML.includes("No ")) { console.log(`${s} trend ${by}: no chart`); failures++; }
        }
      }
    }
  }
  console.log(`${views} views, ${failures} failures`);
  process.exit(failures ? 1 : 0);
})();
