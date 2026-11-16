// Renders a history.html in every suite, both value modes and with and
// without quick runs, against a small DOM stand-in, and checks that nothing
// throws, the markup is balanced and a chart is drawn.
//   node tests/history_check.js history.html
"use strict";
const fs = require("fs");
const vm = require("vm");

const page = fs.readFileSync(process.argv[2], "utf8");
const script = page.match(/<script>([\s\S]*)<\/script>/)[1];
const data = JSON.parse(script.match(/const DATA = (.*);\n/)[1]);

const elements = {};
function element(id) {
  return elements[id] || (elements[id] = {
    id, innerHTML: "", textContent: "", value: "", checked: false, clientWidth: 900,
    attrs: {}, listeners: {}, style: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener(kind, fn) { this.listeners[kind] = fn; },
  });
}
const context = {
  document: { getElementById: element },
  window: { addEventListener() {} },
  localStorage: { getItem: () => null, setItem: () => {} },
  setTimeout, clearTimeout, console,
};
vm.createContext(context);
vm.runInContext(script, context);

function balanced(html, tag) {
  const open = (html.match(new RegExp(`<${tag}[\\s>]`, "g")) || []).length;
  const close = (html.match(new RegExp(`</${tag}>`, "g")) || []).length;
  return open === close;
}
let failures = 0, views = 0;
function check(label) {
  const html = element("main").innerHTML;
  views++;
  for (const tag of ["table", "tbody", "thead", "tr", "div", "svg"]) {
    if (!balanced(html, tag)) { console.log(`${label}: unbalanced <${tag}>`); failures++; }
  }
  if (!html.includes("<svg") && !html.includes("No ")) { console.log(`${label}: no chart`); failures++; }
}
for (const s of data.suites) {
  element("suite").onchange({ target: { value: s.name } });
  for (const mode of ["m-abs", "m-rel"]) {
    element(mode).onclick();
    for (const quick of [false, true]) {
      element("quick").onchange({ target: { checked: quick } });
      check(`${s.name} ${mode} quick=${quick}`);
      const second = s.cases[1];
      if (second) {
        element("main").listeners.click({ target: { closest: sel => sel === "tr.case" ? { dataset: { case: second } } : null } });
        check(`${s.name} ${mode} ${second}`);
        if (!element("main").innerHTML.includes(`<tr class="case on" data-case="${second.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")}"`)) {
          console.log(`${s.name}: clicking a row does not select it`); failures++;
        }
      }
    }
  }
}
console.log(`${data.runs.length} runs, ${views} views, ${failures} failures`);
process.exit(failures ? 1 : 0);
