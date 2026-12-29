// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// 「녹화 준비」 1단계 카드가 이전 권한 기록에 대해 보이는 것(record.js의 setupStale)과, 버튼을 눌렀을 때 먼저 묻는 것(forgetScreen).
// tests/test_app_text.py가 node로 돌린다.
//   node tests/setup_check.js <static 폴더>   →  {show: {상태: {texts, buttons, disabled}}, cancel: {asked, sent}, yes: {asked, sent}} (JSON)
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");

const source = fs.readFileSync(path.join(process.argv[2], "record.js"), "utf8");
function cut(name) {
  const found = source.match(new RegExp(`^(?:async )?function ${name}\\([^)]*\\) \\{[\\s\\S]*?^\\}`, "m"));
  if (!found) throw new Error(`record.js에 ${name}이(가) 없다`);
  return found[0];
}
const body = `${cut("setupStale")}\n${cut("forgetScreen")}`;
const said = ["stale", "staleFix", "forgot", "forgetText"];   // 앱 이름을 받는 글
const T = { setup: new Proxy({}, { get: (_, key) => (said.includes(key) ? (host) => `setup.${key}(${host})` : `setup.${String(key)}`) }) };
const el = (tag, attrs, ...children) => ({ tag, attrs: attrs || {}, children: children.flat() });
const flat = (node) => (node && node.children ? [node, ...node.children.flatMap(flat)] : [node]);

function draw(s, answer) {
  const asked = [], sent = [];
  const context = vm.createContext({ el, T,
    askYes: async (title, text, yes) => { asked.push([title, text, yes]); return answer; },
    setupDo: async (where, data) => { sent.push([where, data]); } });
  const parts = vm.runInContext(`${body}\nsetupStale(${JSON.stringify(s)}, "앱")`, context);
  const all = parts.flatMap(flat);
  return { parts, all, asked, sent, buttons: all.filter((n) => n && n.tag === "button") };
}

const STATES = {
  "처음": { forget: true, asked: [], forgot: [] },
  "다녀옴": { forget: true, asked: ["screen"], forgot: [] },
  "다녀옴/요청 중": { forget: true, asked: ["screen"], forgot: [], asking: "screen" },
  "다녀옴/앱 모름": { forget: false, asked: ["screen"], forgot: [] },
  "지움": { forget: true, asked: ["screen"], forgot: ["screen"] },
  "지움/다시 묻는 중": { forget: true, asked: [], forgot: ["screen"], asking: "screen" },
};

async function main() {
  const out = { show: {} };
  for (const [name, s] of Object.entries(STATES)) {
    const got = draw(s, false);
    out.show[name] = {
      parts: got.parts.map((p) => (p && p.tag ? "el" : String(p))),   // 화면은 이 목록을 그대로 붙인다: el이 아닌 것은 글자로 보인다
      texts: got.all.filter((n) => typeof n === "string" && n.startsWith("setup.") && n.includes("(")),
      buttons: got.buttons.map((b) => b.children[0]),
      disabled: got.buttons.map((b) => !!b.attrs.disabled),
    };
  }
  for (const [name, answer] of [["cancel", false], ["yes", true]]) {
    const got = draw(STATES["다녀옴"], answer);
    await got.buttons[0].attrs.onclick();
    out[name] = { asked: got.asked, sent: got.sent };
  }
  console.log(JSON.stringify(out));
}
main().catch((error) => { console.error(error.stack || String(error)); process.exit(1); });
