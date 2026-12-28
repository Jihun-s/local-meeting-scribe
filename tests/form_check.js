// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// 회의 화면의 「받아쓰기 · 회의록」 양식(app.js의 runForm)이 상태마다 무엇을 보이는지. tests/test_app_text.py가 node로 돌린다.
//   node tests/form_check.js <static 폴더>   →  {상태: {parts, buttons, primary, hint}} (JSON)
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");

const source = fs.readFileSync(path.join(process.argv[2], "app.js"), "utf8");
const body = source.match(/^function runForm\(d\) \{[\s\S]*?^\}/m)[0];
const words = (at) => new Proxy({}, { get: (_, key) => (["langs", "home"].includes(key) ? {} : `${at}.${String(key)}`) });
const el = (tag, attrs, ...children) => ({ tag, attrs: attrs || {}, children: children.flat() });
const flat = (node) => (node && node.children ? [node, ...node.children.flatMap(flat)] : [node]);

const out = {};
for (const [brain, ready] of [["모름", null], ["없음", { ready: false }], ["있음", { ready: true }]]) {
  for (const [stage, has_media] of [["recorded", true], ["recorded", false], ["transcribed", true], ["transcribed", false], ["diarized", true]]) {
    const context = vm.createContext({ el, state: { brain: ready, options: { masters: [] } }, choice: () => el("label"), termChoice: () => el("label"),
      T: { run: words("run"), terms: words("terms"), model: words("model") }, run: () => null, againForm: () => [] });
    const parts = vm.runInContext(`${body}\nrunForm(${JSON.stringify({ stage, has_media, results: "library" })})`, context);
    const all = parts.flatMap(flat);
    const buttons = all.filter((n) => n && n.tag === "button");
    out[`${brain}/${stage}/${has_media ? "녹화 있음" : "녹화 없음"}`] = {
      parts: parts.map((p) => (p && p.tag ? "el" : String(p))),   // 화면은 이 목록을 그대로 붙인다: el이 아닌 것은 글자로 보인다
      buttons: buttons.map((b) => b.children[0]),
      primary: buttons.filter((b) => b.attrs.class === "primary").map((b) => b.children[0]),
      hint: all.includes("run.noModel"),
    };
  }
}
console.log(JSON.stringify(out));
