// Renders every tab of a report.html in both value modes against a small
// DOM stand-in and checks that nothing throws and the markup is balanced.
//   node tests/page_check.js REPORT.html
"use strict";
const fs = require("fs");
const vm = require("vm");

const page = fs.readFileSync(process.argv[2], "utf8");
const script = page.match(/<script>([\s\S]*)<\/script>/)[1];

const elements = {};
function element(id) {
  return elements[id] || (elements[id] = {
    id, innerHTML: "", textContent: "", value: "", attrs: {}, listeners: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener(kind, fn) { this.listeners[kind] = fn; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
  });
}
const context = {
  document: { getElementById: element, querySelectorAll: () => [] },
  localStorage: { getItem: () => null, setItem: () => {} },
  location: { hash: "" },
  history: { replaceState: () => {} },
  console,
};
vm.createContext(context);
vm.runInContext(script, context);

function balanced(html, tag) {
  const open = (html.match(new RegExp(`<${tag}[\\s>]`, "g")) || []).length;
  const close = (html.match(new RegExp(`</${tag}>`, "g")) || []).length;
  return open === close;
}
const tabs = [...element("tabs").innerHTML.matchAll(/data-tab="([^"]+)"/g)].map(m => m[1].replace(/&quot;/g, '"').replace(/&amp;/g, "&"));
let failures = 0;
for (const mode of ["m-norm", "m-abs"]) {
  element(mode).onclick();
  for (const tab of tabs) {
    element("tabs").onclick({ target: { dataset: { tab } } });
    const html = element("main").innerHTML;
    for (const tag of ["table", "tbody", "thead", "tr", "div", "section", "details"]) {
      if (!balanced(html, tag)) { console.log(`${mode} ${tab}: unbalanced <${tag}>`); failures++; }
    }
    if (html.length < 50) { console.log(`${mode} ${tab}: empty`); failures++; }
    // open the first case of a suite tab
    const row = html.match(/<tr class="case" data-case="([^"]+)"/);
    if (row) {
      // a browser's dataset holds the attribute decoded
      const name = row[1].replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
      const target = { closest: sel => sel === "tr.case" ? { dataset: { case: name } } : null };
      const before = html.includes('class="detail"');
      element("main").listeners.click({ target });
      if (element("main").innerHTML.includes('class="detail"') === before) { console.log(`${tab}: a click does not toggle the detail`); failures++; }
    }
  }
}
console.log(`${tabs.length} tabs, ${failures} failures`);
process.exit(failures ? 1 : 0);
