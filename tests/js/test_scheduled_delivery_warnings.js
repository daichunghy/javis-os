"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..", "..");
const file = path.join(root, "dashboard", "tasks.js");
const model = require(file);
const warning = "The external channel reported a delivery error.";
const fixture = {
  rems: { history: [{ id: "partial", status: "done", result: "Report body", fired_at: 1800000000, delivery_warning: warning }] },
  viec: { brains: [{ is_default: true, reminders: [{ id: "weekly", status: "pending", cron: "0 8 * * *",
    cron_human: "Daily", due_at: 1800003600, delivery_warning: warning }] }] },
};
const rendered = model.model(fixture, 1800000000);
const item = rendered.items.find(row => row.id === "rh:partial");
const entry = rendered.log.find(row => row.ref === "rh:partial");
assert.equal(item.st, "done");
assert.equal(entry.ok, false);
assert.equal(entry.text, warning + "\nReport body");
assert.equal(rendered.fails.length, 0);
const ctx = { window: { t: k => k, ic: () => "" }, document: {}, localStorage: { getItem: () => null, setItem() {} } };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(file, "utf8").replace(
  "window.JavisTasks = {",
  "window._t = { detail: detailHtml, setAi: function (ai) { S = { ai: ai, sel: null, hidden: {} }; } };\n  window.JavisTasks = {"
), ctx);
ctx.window._t.setAi(rendered);
assert.ok(ctx.window._t.detail(item).includes(warning));
assert.ok(ctx.window._t.detail(rendered.recurring.find(row => row.id === "r:weekly")).includes(warning));
console.log("ok   history warns without rerunning work, and details show one-time and recurring delivery failures");
