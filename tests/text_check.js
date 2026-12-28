// 언어 파일(text.<언어>.js)을 바탕(text.ko.js)과 견준다. tests/test_app_text.py가 node로 돌린다.
//   node tests/text_check.js <static 폴더> <언어>   →  문제의 목록(JSON). 없으면 []
// 보는 것: 빠진 글, 바탕에 없는 글, 꼴이 다른 글, 함수의 인자 수, 같은 값을 넣었을 때 빠진 값(변수 누락), 섞인 한글.
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");

const [dir, lang] = process.argv.slice(2);
const HANGUL = /[ㄱ-ㆎ가-힣]/;
const KEEP = new Set(["한국어"]);   // 언어의 이름은 그 언어의 글자로 둔다
const FILE = /[^\s「」“”"'()（），。、]*\.(md|txt|srt|toml|json)(?![A-Za-z])/g;   // 파일 이름은 어느 언어에서나 진짜 이름 그대로 적는다(…_회의록.이전.md)
const korean = (text) => !KEEP.has(text) && HANGUL.test(text.replace(FILE, ""));
const KITS = [   // 함수에 넣어 볼 값들. 바탕이 받아들이는 묶음만 쓴다
  [17, 23, 41, 53, 67, 79],
  ["⟦가⟧", "⟦나⟧", "⟦다⟧", "⟦라⟧", "⟦마⟧", "⟦바⟧"],
  ["⟦가⟧", 23, 41, 53, 67, 79],
  [17, "⟦나⟧", 41, 53, 67, 79],
  ["⟦가⟧", "⟦나⟧", 41, 53, 67, 79],
  [true, "⟦나⟧", "⟦다⟧", 53, 67, 79],
  [false, "⟦나⟧", "⟦다⟧", 53, 67, 79],
  [23, 17, 41, 53, 67, 79],
  [17, 17, 41, 53, 67, 79],
  [1, 1, 1, 1, 1, 1],
  [0, 0, 0, 0, 0, 0],
];

function load(files) {
  const window = {};
  const context = vm.createContext({ window });
  for (const name of files) vm.runInContext(fs.readFileSync(path.join(dir, name), "utf8"), context, { filename: name });
  return window;
}

const kind = (v) => (Array.isArray(v) ? "array" : v === null ? "null" : typeof v);
const shown = (v) => (typeof v === "string" ? v : JSON.stringify(v) || String(v));
const problems = [];
const say = (where, problem) => problems.push({ where, problem });

function call(fn, args) {
  try { return { value: fn(...args) }; } catch (e) { return { error: String(e) }; }
}

function compareFunctions(base, over, where) {
  if (base.length !== over.length) say(where, `인자 수가 다르다: 바탕 ${base.length}, 번역 ${over.length}`);
  for (const kit of KITS) {
    const args = kit.slice(0, Math.max(base.length, 1));
    const a = call(base, args);
    if (a.error) continue;   // 바탕이 받지 않는 값
    const b = call(over, args);
    if (b.error) { say(where, `바탕은 되는 값에서 오류: ${b.error} (값: ${JSON.stringify(args)})`); continue; }
    if (kind(a.value) !== kind(b.value)) { say(where, `돌려주는 꼴이 다르다: 바탕 ${kind(a.value)}, 번역 ${kind(b.value)}`); continue; }
    const before = shown(a.value), after = shown(b.value);
    if (/undefined|NaN|\[object /.test(after) && !/undefined|NaN|\[object /.test(before)) say(where, `값이 비어 나온다: ${after}`);
    if (korean(after.replace(/⟦.⟧/g, ""))) say(where, `한글이 섞여 있다: ${after}`);
    for (const arg of args) {
      const token = String(arg);
      if (typeof arg === "boolean" || token.length < 2) continue;
      if (before.includes(token) && !after.includes(token)) say(where, `바탕에 나온 값 ${token}이(가) 번역에 없다: ${after}`);
    }
  }
}

function compare(base, over, where) {
  if (over === undefined) return say(where, "빠졌다");
  if (kind(base) !== kind(over)) return say(where, `꼴이 다르다: 바탕 ${kind(base)}, 번역 ${kind(over)}`);
  if (typeof base === "function") return compareFunctions(base, over, where);
  if (typeof base === "string") {
    if (base && !over) say(where, "비어 있다");
    if (korean(over)) say(where, `한글이 섞여 있다: ${over}`);
    return;
  }
  if (base && typeof base === "object") {
    for (const key of Object.keys(base)) compare(base[key], over[key], where ? `${where}.${key}` : key);
    for (const key of Object.keys(over)) if (!(key in base)) say(where ? `${where}.${key}` : key, "바탕에 없는 글이다");
    return;
  }
  if (base !== over) say(where, `값이 다르다: 바탕 ${base}, 번역 ${over}`);
}

const base = load(["text.ko.js"]);
const all = load(["text.ko.js", `text.${lang}.js`]);
const mine = (all.TEXT_IN || {})[lang];
if (!mine) {
  say("", `text.${lang}.js가 addText("${lang}", …)를 부르지 않았다`);
} else {
  compare(base.TEXT, mine.text, "");
  for (const [platform, tree] of Object.entries(base.TEXT_FOR)) compare(tree, (mine.textFor || {})[platform], `TEXT_FOR.${platform}`);
  for (const platform of Object.keys(mine.textFor || {})) if (!(platform in base.TEXT_FOR)) say(`TEXT_FOR.${platform}`, "바탕에 없는 OS다");
  if (mine.text && mine.text.locale === base.TEXT.locale) say("locale", "바탕과 같은 날짜 형식이다");
  // 덮은 뒤의 화면 글: OS마다 끝까지 합쳐 보고 한글이 남지 않았는지 본다
  for (const platform of ["mac", ...Object.keys(base.TEXT_FOR)]) {
    const merged = load(["text.ko.js", `text.${lang}.js`]);
    merged.useTextFor(platform);
    const walk = (node, where) => {
      if (typeof node === "string") { if (korean(node)) say(`(${platform}) ${where}`, `합친 뒤에도 한글이다: ${node}`); }
      else if (node && typeof node === "object") for (const [key, value] of Object.entries(node)) walk(value, where ? `${where}.${key}` : key);
    };
    walk(merged.TEXT, "");
  }
}
process.stdout.write(JSON.stringify(problems, null, 1));
