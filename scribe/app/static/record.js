// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// 녹화, 녹화 대상 고르기, 준비 화면(권한), 저장 위치. app.js보다 먼저 읽히고, 그 안의 것(state, el, api, post, T …)은 불릴 때 쓴다.
"use strict";
const rec = { status: null, timer: null, opts: null, note: "", targets: null, targetError: "", pick: null, sound: "all", mode: "audio",
  setup: null, setupTimer: null, setupNote: "", places: null, placeNote: {}, placeTimer: null, prefNote: "", muting: false, muteNote: "",
  micOpen: false, switching: null, micNote: "",   // 녹음 중에 마이크 바꾸기: 목록을 펼쳤는가, 바꾸는 중인 기기, 못 바꾼 까닭
  outputs: null, outputSig: "", outputDevice: null, listen: null, listenSig: "", listenAt: 0, listenTimer: null, playSig: "",   // 녹화 전 소리 확인
  micQuietSince: 0 };   // 소리 확인에서 마이크가 거의 무음이 된 때 (0이면 들리고 있다)

function fill(box, ...children) {   // replaceChildren은 null이나 false를 글자로 그린다. 없는 것은 빼고 넣는다
  box.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
}

function recBusy() {
  return rec.status && rec.status.state !== "idle";
}

function recOptions() {   // 이번 녹화에 쓸 값. 처음에는 이 PC의 기본값
  const o = state.options.recording || {};
  if (!rec.opts) rec.opts = { name: "", mic: true, then: o.then || "none", terms: state.options.masters.includes(o.terms) ? o.terms : "" };
  return rec.opts;
}

function meterValue(db) {
  return db === null || db === undefined ? 0 : Math.max(0, Math.min(100, Math.round(((db + 60) / 60) * 100)));
}

function meterText(db) {
  return db === null || db === undefined ? T.rec.noSound : T.rec.db(Math.round(db));
}

const ICON_PATHS = {   // 24×24 선 그림. 스피커(PC 소리)와 마이크. 끄면 사선을 긋는다
  system: ["M4 9.5h3.5L12 6v12l-4.5-3.5H4z", "M15.5 9.5a3.5 3.5 0 0 1 0 5", "M18 7a7 7 0 0 1 0 10"],
  mic: ["M9.5 5.5a2.5 2.5 0 0 1 5 0v5a2.5 2.5 0 0 1-5 0z", "M6.5 10.5a5.5 5.5 0 0 0 11 0", "M12 16v3.5", "M9 19.5h6"],
  off: "M4.5 4.5l15 15",
};

function trackIcon(track, off) {
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const paths = off ? [...ICON_PATHS[track].slice(0, track === "system" ? 1 : undefined), ICON_PATHS.off] : ICON_PATHS[track];
  for (const d of paths) {
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function meter(label, db, track, off, cut) {   // off: 끈 트랙인가. 끄고 켤 수 없는 녹화 도구면 undefined(단추를 그리지 않는다). cut: 기기 연결이 끊겼다
  const can = off !== undefined;
  const node = el("div", { class: "meter", "data-meter": track },
    can && el("button", { type: "button", class: "mute", onclick: () => toggleMute(track) }),
    el("span", {}, label),
    el("progress", { max: "100", "aria-label": label }),
    el("span", { class: "meter-db" }));
  setMeter(node, db, off, cut);
  return node;
}

function setMeter(node, db, off, cut) {
  if (!node) return;
  node.classList.toggle("off", !!(off || cut));
  node.querySelector("progress").value = off || cut ? 0 : meterValue(db);
  node.querySelector(".meter-db").textContent = cut ? T.rec.cut : off ? T.rec.off : meterText(db);
  const button = node.querySelector("button.mute"), track = node.getAttribute("data-meter");
  if (!button || button.getAttribute("data-off") === String(!!off)) return;
  const label = track === "mic" ? (off ? T.rec.micOn : T.rec.micOff) : (off ? T.rec.systemOn : T.rec.systemOff);
  button.setAttribute("data-off", String(!!off));   // 이름이 할 일(끄기/켜기)을 말하므로 aria-pressed는 쓰지 않는다
  button.setAttribute("aria-label", label);
  button.title = label;
  button.replaceChildren(trackIcon(track, !!off));
}

async function toggleMute(track) {   // 녹음 중에 끄고 켠다. 녹화 도구가 답한 뒤의 상태로만 바꾼다
  const s = rec.status;
  if (!s || !s.muted || rec.muting) return;
  rec.muting = true;
  let got;
  try {
    got = await post("/api/record/mute", { track, off: !s.muted[track] });
  } catch (e) {
    got = { error: e.message === "locked" ? "" : T.failed };
  }
  rec.muting = false;
  rec.muteNote = got.error || "";
  if (!got.error) rec.status = got;
  renderRecord();
}

const HEARD_DB = -40;   // 마이크 목록에서 「소리 들림」으로 보이는 크기(서버의 LOUDER_MIN과 같다)

function canSwitchMic(s, input) {   // 녹음 중에 마이크를 바꿀 수 있는 녹화 도구일 때. 기기가 하나여도 목록을 보인다(고르는 곳이 있다는 것을 알게)
  return !!(s.mic && input && input.switch && input.state !== "none" && input.inputs && input.inputs.length > 0);
}

function micLevel(s, input, x) {   // 그 기기에서 지금 들리는 소리(dB). 녹음 중인 기기는 마이크 막대와 같고, 가상 장치는 재지 않는다
  if (x.id === input.id) return s.muted && s.muted.mic ? null : s.levels.mic;
  const others = s.levels.others || {};
  return typeof others[x.id] === "number" ? others[x.id] : null;
}

function setMicRow(row, db) {
  const heard = typeof db === "number" && db > HEARD_DB;
  row.classList.toggle("heard", heard);
  row.style.setProperty("--lv", typeof db === "number" ? String(meterValue(db) / 100) : "0");
  row.querySelector(".mic-heard").textContent = heard ? T.rec.micHeard : "";
}

function louderMic(input) {   // 고른 마이크보다 뚜렷이 크게 들리는 다른 기기(목록을 펼쳤거나 바꾸는 중이면 알리지 않는다)
  if (rec.micOpen || rec.switching || !input.louder || input.louder === input.id) return null;
  return input.inputs.find((x) => x.id === input.louder) || null;
}

function setLouder(box, input) {   // 1초마다: 다시 그리지 않고 깜빡임과 알림 글만 바꾼다(펼친 목록이 누르는 도중에 사라지지 않게)
  const louder = louderMic(input), button = box.querySelector(".mic-pick-button"), note = box.querySelector(".mic-louder");
  if (button) button.classList.toggle("louder", !!louder);
  if (!note) return;
  note.hidden = !louder;
  note.textContent = louder ? T.rec.micLouder(louder.name) : "";
}

function micPicker(s, input) {   // 녹화 중 카드의 「마이크: 이름 ▾」. 다른 마이크에서 소리가 크게 들리면 흔들리며 알린다
  const button = el("button", { type: "button", class: "mic-pick-button",
    "aria-expanded": String(rec.micOpen), "aria-haspopup": "listbox", disabled: !!rec.switching, title: T.rec.micPick,
    onclick: () => openMicList(!rec.micOpen) },
    trackIcon("mic", false),
    el("span", { class: "mic-pick-name" }, rec.switching ? T.rec.micSwitching : T.rec.micDevice(input.name)),
    el("span", { class: "mic-pick-caret", "aria-hidden": "true" }, rec.micOpen ? "▴" : "▾"));
  const list = rec.micOpen && el("div", { class: "mic-list", role: "listbox", "aria-label": T.rec.micPick,
    onkeydown: (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault();   // 좁은 창: 목록만 접고 서랍은 그대로
      openMicList(false);
    } },
    input.inputs.map((x) => {
      const now = x.id === input.id;
      const row = el("button", { type: "button", role: "option", "aria-selected": String(now), class: "mic-row" + (now ? " now" : ""),
        "data-mic": x.id, onclick: () => switchMic(x.id) },
        el("span", { class: "mic-bars", "aria-hidden": "true" }, el("i"), el("i"), el("i")),
        el("span", { class: "mic-name" }, x.name),
        el("span", { class: "mic-heard" }),
        now && el("span", { class: "mic-tag" }, T.rec.micNow),
        x.virtual && el("span", { class: "mic-tag" }, T.rec.virtualMark));
      setMicRow(row, micLevel(s, input, x));
      return row;
    }));
  const box = el("div", { class: "mic-pick" }, button,
    el("p", { class: "rec-alert mic-louder", role: "status", hidden: true }),
    list, rec.micOpen && el("p", { class: "hint" }, T.rec.micListHint),
    rec.micNote && el("p", { class: "rec-alert", role: "alert" }, rec.micNote));
  setLouder(box, input);
  return box;
}

function openMicList(open) {
  Object.assign(rec, { micOpen: open, micNote: "" });
  renderRecord();
  const box = $("record");
  const focus = box && box.querySelector(open ? ".mic-row.now" : ".mic-pick-button");
  if (focus) focus.focus();
}

async function switchMic(id) {   // 녹화 도구가 새 기기를 띄운 뒤의 상태로만 바꾼다. 못 바꾸면 앞의 기기로 그대로 녹음한다
  const s = rec.status, input = s && s.input;
  if (!input || rec.switching) return;
  if (id === input.id) return openMicList(false);
  Object.assign(rec, { switching: id, micOpen: false, micNote: "" });
  renderRecord();
  let got;
  try {
    got = await post("/api/record/mic", { device: id });
  } catch (e) {
    got = { error: e.message === "locked" ? "" : T.failed };
  }
  const name = (input.inputs.find((x) => x.id === id) || {}).name || id;
  rec.switching = null;
  rec.micNote = got.error ? T.rec.micNotSwitched(name, got.error) : "";
  if (!got.error) rec.status = got;
  renderRecord();
  const button = $("record") && $("record").querySelector(".mic-pick-button");
  if (button) button.focus();
}

function renderRecord() {
  drawRecord();
  renderBar();   // 좁은 창에서는 이 칸이 서랍 안에 있다
}

function drawRecord() {
  const box = $("record"), o = state.options.recording, s = rec.status;
  if (!box) return;
  tellShell();
  if (!o || !o.available) return box.replaceChildren(el("p", { class: "hint" }, T.rec.unavailable));
  if (recBusy()) {
    const stopping = s.state === "stopping", quiet = s.quiet.system >= 30;
    const input = s.state === "recording" && s.input ? s.input : null;   // 녹음하는 마이크 기기(녹화 도구가 알려 줄 때만)
    const micCut = !!(input && ["gone", "changed", "failed"].includes(input.state)), micNone = !!(input && input.state === "none");
    const noMic = !!(s.state === "recording" && s.mic && (!input || input.state === "on") && s.seconds > 5 && s.levels.t && s.levels.mic === null);
    const head = stopping ? T.rec.finishing : s.state === "starting" ? T.rec.starting : T.rec.live(clock(s.seconds));
    const muted = s.state === "recording" && s.muted ? s.muted : null;   // 끄고 켤 수 있는 녹화 도구일 때만
    const anyOff = !!(muted && (muted.system || (s.mic && muted.mic)));
    const picker = canSwitchMic(s, input);
    const screen = s.state === "recording" && s.screen ? s.screen : null;
    const gone = screen && screen.state === "gone" ? screen : null;   // 찍던 창이 닫혔다: 저절로 끝나기까지 세거나, 소리만 계속
    const hidden = !!screen && screen.state === "hidden";              // 찍던 창을 최소화해 그림이 멈춰 있다
    const shape = [s.state, s.video, s.mic, quiet, noMic, !!muted, gone && (gone.keep ? "keep" : "gone"), hidden, input && [input.state, input.name, input.default, input.available].join("/"),
      picker && [input.id, input.inputs.map((x) => x.id + (x.virtual ? "*" : "")).join(","), rec.micOpen, rec.switching, rec.micNote].join("/")].join("|");
    const live = box.firstElementChild;
    if (live && live.getAttribute("data-shape") === shape) {
      // 모양이 그대로면 글자와 막대만 바꾼다. 1초마다 버튼을 새로 만들면 누르는 도중에 사라져 눌리지 않고, 키보드 초점도 잃는다
      live.querySelector("strong").textContent = head;
      setMeter(live.querySelector('[data-meter="system"]'), s.levels.system, muted ? muted.system : undefined);
      setMeter(live.querySelector('[data-meter="mic"]'), s.levels.mic, muted ? muted.mic : undefined, micCut);
      if (quiet) live.querySelector(".rec-quiet").textContent = T.rec.quiet(s.quiet.system);
      if (gone && !gone.keep) live.querySelector(".rec-screen-left").textContent = T.rec.screenGone(Math.ceil(gone.left));
      if (picker) setLouder(live, input);
      if (picker) live.querySelectorAll(".mic-row").forEach((row) => setMicRow(row, micLevel(s, input, input.inputs.find((x) => x.id === row.getAttribute("data-mic")) || {})));
      const note = live.querySelector(".rec-muted"), problem = live.querySelector(".rec-mute-problem");
      if (note) note.hidden = !anyOff;
      if (problem) {
        problem.textContent = rec.muteNote;
        problem.hidden = !rec.muteNote;
      }
      return;
    }
    return box.replaceChildren(el("div", { class: "rec-live", role: "status", "data-shape": shape },
      el("div", { class: "rec-head" }, el("span", { class: "rec-dot" + (stopping ? " off" : "") }),
        el("strong", {}, head),
        el("span", { class: "hint" }, s.video ? T.rec.withVideo : T.rec.audioOnly)),
      s.state === "recording" && el("div", { class: "meters" + (muted ? " with-mute" : "") },
        meter(T.rec.system, s.levels.system, "system", muted ? muted.system : undefined),
        s.mic && !micNone && meter(T.rec.mic, s.levels.mic, "mic", muted ? muted.mic : undefined, micCut)),
      picker ? micPicker(s, input) : input && input.name && el("p", { class: "hint rec-input-line" }, T.rec.micDevice(input.name)),
      input && input.state === "on" && input.default && el("p", { class: "hint" }, T.rec.micMoved(input.default, input.name)),
      input && input.state === "gone" && el("p", { class: "rec-alert", role: "alert" }, T.rec.micGone(input.name)),
      input && input.state === "changed" && el("p", { class: "rec-alert", role: "alert" }, T.rec.micChanged),
      input && input.state === "failed" && el("p", { class: "rec-alert", role: "alert" }, T.rec.micFailed),
      micNone && el("p", { class: "hint" }, T.rec.micNoneLive),
      micNone && input.available && el("p", { class: "rec-alert", role: "alert" }, T.rec.micLate(input.available)),
      muted && el("p", { class: "hint rec-muted", hidden: !anyOff }, T.rec.mutedNote),
      muted && el("p", { class: "rec-alert rec-mute-problem", role: "alert", hidden: !rec.muteNote }, rec.muteNote),
      gone && el("div", { class: "rec-screen", role: "alert" },
        el("p", { class: "rec-alert rec-screen-left" + (gone.keep ? "" : " rec-ending") }, gone.keep ? T.rec.screenKept : T.rec.screenGone(Math.ceil(gone.left))),
        !gone.keep && el("div", { class: "buttons" },
          el("button", { type: "button", onclick: keepRecording }, T.rec.keepGoing),
          el("button", { type: "button", onclick: stopRecording }, T.rec.stopNow))),
      hidden && el("p", { class: "rec-alert rec-hidden", role: "alert" }, T.rec.screenHidden),
      quiet && el("p", { class: "rec-alert rec-quiet" }, T.rec.quiet(s.quiet.system)),
      noMic && el("p", { class: "rec-alert" }, T.rec.noMic),
      el("button", { type: "button", class: "primary", disabled: stopping, onclick: stopRecording }, T.rec.stop),
      el("p", { class: "hint" }, T.rec.tell)));
  }
  const last = s && s.last;
  fill(box,
    el("div", { class: "rec-buttons" },
      el("button", { type: "button", class: "primary", onclick: () => openRecord("audio") }, T.rec.audio),
      el("button", { type: "button", onclick: () => openRecord("video") }, T.rec.video)),
    (rec.note || last) && el("div", { class: "model-note", role: "status" }, rec.note || endNote(last),
      !rec.note && last.meeting && [" ", el("a", { href: `#/m/${last.meeting}` }, T.rec.open)]));
}

function endNote(last) {   // 끝난 녹화를 알리는 글
  return (last.ok ? (last.ended === "screen" ? T.rec.screenEnded : T.rec.done) : last.ended === "cut" ? T.rec.cutShort : T.rec.failed)(last.message);
}

async function startRecording(choice) {
  const d = recOptions();
  rec.note = "";
  if (state.barNote && state.barNote[1] === "record") tellBar("");   // 앞의 녹화를 알리던 글은 카드에서도 막대 아래에서도 내린다
  const body = { ...choice, mic: d.mic, then: d.then };
  const inputs = rec.inputs && rec.inputs.inputs;
  if (d.mic && rec.micDevice && inputs && inputs.some((x) => x.id === rec.micDevice)) body.mic_device = rec.micDevice;
  const outs = rec.outputs && rec.outputs.outputs;
  if (rec.outputDevice && outs && outs.some((x) => x.id === rec.outputDevice)) body.output_device = rec.outputDevice;
  if (d.name.trim()) body.name = d.name.trim();
  if (d.terms) body.terms = d.terms;
  if (lastPlace()) body.project = lastPlace();
  let got;
  try {
    got = await post("/api/record/start", body);
  } catch (e) {
    if (e.message !== "locked") rec.note = T.failed;
    tellBar(rec.note, "record");
    return renderRecord();
  }
  if (got.need === "setup") {
    rec.setupNote = got.error;
    location.hash = "#/setup";
    return;
  }
  if (got.error) {
    rec.note = got.error;
    tellBar(rec.note, "record");
    return renderRecord();
  }
  rec.status = got;
  rec.muteNote = "";
  Object.assign(rec, { micOpen: false, switching: null, micNote: "" });
  d.name = "";
  if (state.view === "record") location.hash = state.id ? `#/m/${state.id}` : "#/";
  renderRecord();
  watchRecord();
}

async function keepRecording() {   // 찍던 창이 닫혔어도 끝내지 않고 소리를 계속 녹음한다
  const got = await post("/api/record/keep").catch(() => null);
  if (got && !got.error) rec.status = got;
  renderRecord();
}

async function stopRecording() {
  rec.status = await post("/api/record/stop").catch(() => rec.status);
  renderRecord();
  watchRecord();
}

function watchRecord() {
  clearTimeout(rec.timer);
  if (!recBusy()) return;
  rec.timer = setTimeout(async () => {
    const before = rec.status;
    rec.status = await api("/api/record").catch(() => before);
    const ended = !recBusy() && !!before && before.state !== "idle";
    if (ended) await recorded();
    renderRecord();
    const last = ended && rec.status.last;
    if (last && !last.ok) tellBar(endNote(last), "record");   // 잘 끝났으면 그 회의로 간다. 카드의 「회의 열기」는 옮기지 않는다: 이 줄은 누르면 서랍이 열린다
    watchRecord();
  }, 1000);
}

async function recorded() {   // 녹화가 끝났다: 새 회의를 목록에 올리고 그리로 간다
  const last = rec.status.last;
  await refresh();
  if (last && last.ok && last.meeting) location.hash = `#/m/${last.meeting}`;
}

// --- 셸 앱(창과 메뉴 막대를 맡는 껍데기)과 주고받는 말. 브라우저에서는 아무 일도 하지 않는다 ---

function tellShell() {   // 메뉴 막대가 녹화 중인지, 얼마나 됐는지 보여 줄 수 있게
  const shell = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.scribe;
  if (!shell) return;
  const s = rec.status || { state: "idle" }, o = state.options.recording;
  shell.postMessage({ state: s.state, seconds: Math.floor(s.seconds || 0), video: !!s.video, ok: s.last ? !!s.last.ok : null, available: !!(o && o.available) });
}

function shellCommand(name) {   // 메뉴 막대와 Cmd-Q가 부른다. 화면의 버튼과 같은 길을 탄다. 끝내기는 묻지 않고 바로 끝내면 true (로그아웃 때 앱이 본다)
  if (name === "start" && !recBusy()) startRecording({ video: "none" });
  else if (name === "stop" && recBusy()) stopRecording();
  else if (name === "quit") {
    const calm = !recBusy() && !state.meetings.some(activeJob) && !(state.brain && state.brain.started);
    if (calm) quit({});   // 물을 것이 없으면 바로 끝낸다
    else if (!document.querySelector("dialog.ask")) askQuit();
    return calm;
  }
}

// --- 새 녹화: 담을 것(소리만 / 화면 포함)과 옵션을 정하고 「녹화 시작」을 눌러야 시작한다 ---

function openRecord(mode) {
  rec.note = "";
  closeSide();   // 이미 이 화면이면 주소가 바뀌지 않는다
  const to = `#/record/${mode}`;
  if (location.hash === to) routeRecord(mode);
  else location.hash = to;
}

async function routeRecord(mode) {
  Object.assign(rec, { targets: null, targetError: "", pick: null, sound: "all", mode });
  renderTargets();
  loadInputs();
  if (mode === "video") await loadTargets();
}

// --- 녹음할 마이크: 새 녹화 화면이 열려 있는 동안 3초마다 목록을 다시 읽어 꽂고 뽑는 것을 따라간다 ---

async function loadInputs() {
  clearTimeout(rec.inputTimer);
  if (state.view !== "record" || recBusy()) return;
  const [got, outs] = await Promise.all([api("/api/record/inputs").catch(() => null), api("/api/record/outputs").catch(() => null)]);
  if (state.view !== "record") return;
  const sig = JSON.stringify(got), outSig = JSON.stringify(outs), could = canCheck(), changed = sig !== rec.inputSig || outSig !== rec.outputSig;
  if (outSig !== rec.outputSig) {
    Object.assign(rec, { outputs: outs, outputSig: outSig });
    const list = outs && outs.outputs;
    if (rec.outputDevice && !(list && list.some((x) => x.id === rec.outputDevice))) rec.outputDevice = null;   // 고른 스피커가 빠졌다: 기본 출력으로
  }
  if (changed) {   // 바뀐 때만 다시 그린다: 펼쳐 둔 목록이 3초마다 닫히지 않게
    Object.assign(rec, { inputs: got, inputSig: sig });
    if (could !== canCheck()) renderTargets();   // 소리 확인 카드가 생기거나 없어진다
    else renderInput();
  }
  if (canCheck()) listenTick();
  if ((got && got.inputs) || canCheck()) rec.inputTimer = setTimeout(loadInputs, 3000);   // 목록을 모르는 녹화 도구(옛 판)면 다시 묻지 않는다
}

function chosenInput() {   // 녹음할 마이크: 고른 기기, 없으면 기본 입력, 그것도 없으면 첫 기기
  const got = rec.inputs, list = got && got.inputs;
  if (!list || !list.length) return null;
  return list.find((x) => x.id === rec.micDevice) || list.find((x) => x.id === got.default) || list[0];
}

function inputLabel(x, chosen) {
  const marks = [x.id === chosen && T.rec.defaultMark, x.virtual && T.rec.virtualMark].filter(Boolean);
  return marks.length ? `${x.name} (${marks.join(" · ")})` : x.name;
}

function inputBox() {   // 녹화 도구가 목록을 모르면(Windows, 옛 판) 아무것도 그리지 않는다
  const got = rec.inputs, list = got && got.inputs;
  if (!list) return [];
  if (!list.length) return [el("p", { class: "notice" }, T.rec.inputNone)];
  if (!recOptions().mic) return [];
  if (rec.micDevice && !list.some((x) => x.id === rec.micDevice)) rec.micDevice = null;   // 고른 기기가 빠졌다: 기본 입력으로
  const chosen = chosenInput();
  return [
    el("label", { class: "field wide" }, el("span", {}, T.rec.input),   // 기기가 하나여도 고르는 칸으로 보인다(꽂으면 여기에 늘어난다)
      el("select", { onchange: (e) => { rec.micDevice = e.target.value; renderInput(); } },
        list.map((x) => el("option", { value: x.id, selected: x.id === chosen.id }, inputLabel(x, got.default))))),
    list.length > 1 && el("p", { class: "hint" }, T.rec.inputKeep),
    chosen.virtual && el("p", { class: "notice" }, T.rec.inputVirtual),
  ];
}

function renderInput() {
  const box = $("rec-input"), check = $("rec-mic"), list = rec.inputs && rec.inputs.inputs;
  if (check) check.disabled = !!(list && !list.length);   // 마이크가 없으면 고를 것이 없다
  if (box) fill(box, inputBox());
  renderCheck();
}

// --- 녹화 전 소리 확인: 마이크와 스피커를 고르고 그 자리에서 시험한다(녹화 도구가 --listen을 할 수 있을 때만. Mac은 출력 기기를 고르지 않고 시험만) ---
// 화면이 열려 있는 동안 0.25초마다 듣기의 상태를 묻는다. 묻지 않으면 서버가 듣기를 끝낸다(화면을 떠나면 마이크를 놓는다).
// 창을 닫았거나 가려져 보이지 않는 동안에도 묻지 않는다: 숨은 화면도 계속 돌기 때문에, 스스로 멈추지 않으면 마이크를 붙잡고 있게 된다.

function canCheck() {
  return !!(rec.outputs && rec.outputs.listen);
}

function listenWanted() {
  const d = recOptions(), mic = chosenInput();
  return { mic: d.mic, ...(d.mic && mic ? { mic_device: mic.id } : {}), ...(rec.outputDevice ? { output_device: rec.outputDevice } : {}) };
}

async function listenTick() {
  clearTimeout(rec.listenTimer);
  if (state.view !== "record" || recBusy() || !canCheck() || document.hidden) return;
  const want = JSON.stringify(listenWanted());
  let now = await api("/api/record/listen").catch(() => null);
  if (state.view !== "record" || recBusy()) return;
  const stale = !now || now.state !== "on" || rec.listenSig !== want;
  if (stale && (rec.listenSig !== want || Date.now() - rec.listenAt > 3000)) {   // 듣기가 곧바로 끝나는 기기면 3초에 한 번만 다시 띄운다
    Object.assign(rec, { listenSig: want, listenAt: Date.now() });
    now = await post("/api/record/listen", JSON.parse(want)).catch(() => now);
  }
  showListen(now);
  rec.listenTimer = setTimeout(listenTick, 250);
}

document.addEventListener("visibilitychange", () => { if (!document.hidden) listenTick(); });   // 창이 다시 보이면 소리 확인을 잇는다

const SILENT_DB = -60, SILENT_SECONDS = 5;   // 소리 확인에서 마이크가 이보다 작게 이만큼 이어지면 알린다(블루투스 이어폰이 다른 기기에 붙어 있을 때 등)

function micSilent(l) {
  const db = (l.levels || {}).mic, open = l.state === "on" && l.devices && l.devices.mic;
  if (!open || (typeof db === "number" && db > SILENT_DB) || (l.play && l.play.state === "playing")) rec.micQuietSince = 0;
  else if (!rec.micQuietSince) rec.micQuietSince = Date.now();
  return !!rec.micQuietSince && Date.now() - rec.micQuietSince >= SILENT_SECONDS * 1000;
}

function showListen(now) {
  rec.listen = now && !now.error ? now : null;
  const l = rec.listen || {}, levels = l.levels || {}, sig = JSON.stringify([l.state, l.devices, l.play, micSilent(l)]);
  if (sig !== rec.playSig) {   // 시험의 차례나 기기가 바뀌었다: 카드를 다시 그린다
    rec.playSig = sig;
    renderCheck();
  }
  setMeter(document.querySelector('#rec-check [data-meter="mic"]'), levels.mic);
  setMeter(document.querySelector('#rec-check [data-meter="system"]'), levels.system);
}

async function checkDo(what) {
  const got = await post("/api/record/listen/do", { what }).catch(() => null);
  if (got && !got.error) showListen(got);
}

function renderCheck() {
  const box = $("rec-check");
  if (box) fill(box, checkBox());
}

function checkBox() {
  const d = recOptions(), list = rec.inputs && rec.inputs.inputs, outs = (rec.outputs && rec.outputs.outputs) || [];
  const l = rec.listen || {}, devices = l.devices || {}, levels = l.levels || {}, play = l.play || {};
  const busy = !!play.state && play.state !== "done", on = l.state === "on";
  const named = outs.find((x) => x.id === rec.outputs.default);
  const label = (what, doing) => (play.state === doing ? T.check[doing === "keep" ? "keeping" : doing === "playing" ? "playing" : "toning"] : what);
  return [
    el("div", { class: "card-head" }, el("strong", {}, T.check.title)),
    el("p", { class: "hint" }, T.check.intro),
    el("label", { class: "check" }, el("input", { type: "checkbox", id: "rec-mic", checked: d.mic, disabled: !!(list && !list.length),
      onchange: (e) => { d.mic = e.target.checked; renderInput(); listenTick(); } }), el("span", {}, T.rec.useMic)),
    el("div", { class: "rec-input" }, inputBox()),
    d.mic && list && list.length > 0 && [
      el("div", { class: "meters" }, meter(T.check.mic, levels.mic, "mic")),
      el("p", { class: "hint" }, T.check.micHint),
      on && !devices.mic && el("p", { class: "notice" }, T.check.micClosed),
      on && devices.mic && micSilent(l) && el("p", { class: "notice", role: "status" }, T.check.micSilent),
      el("div", { class: "buttons" }, el("button", { type: "button", disabled: !on || !devices.mic || busy, onclick: () => checkDo("keep") },
        play.state === "keep" ? T.check.keeping : play.state === "playing" ? T.check.playing : T.check.keep))],
    el("div", { class: "rec-input" },
      outs.length > 0 && el("label", { class: "field wide" }, el("span", {}, T.check.output),
        el("select", { onchange: (e) => { rec.outputDevice = e.target.value || null; listenTick(); } },
          el("option", { value: "", selected: !rec.outputDevice }, T.check.defaultOutput(named ? named.name : null)),
          outs.map((x) => el("option", { value: x.id, selected: x.id === rec.outputDevice }, x.name)))),
      el("p", { class: "hint" }, outs.length ? T.check.speakerPick : T.check.speakerAll)),
    el("div", { class: "meters" }, meter(T.check.speaker, levels.system, "system")),
    el("div", { class: "buttons" }, el("button", { type: "button", disabled: !on || busy, onclick: () => checkDo("tone") }, label(T.check.tone, "tone"))),
    !on && el("p", { class: "hint", role: "status" }, T.check.starting),
    play.error && el("p", { class: "notice" }, play.error),
  ].flat();   // el과 fill은 한 겹만 푼다: 마이크 줄의 묶음을 여기서 푼다
}

async function loadTargets() {   // 창·앱·모니터의 목록. 스스로 시작하지는 않는다: 믿는다고 해 둔 앱의 창도 골라 두기만 한다
  Object.assign(rec, { targets: null, targetError: "", pick: null, sound: "all" });
  renderTargets();
  let got;
  try {
    got = await api("/api/record/targets");
  } catch (e) {
    if (e.message === "locked") return;
    got = { error: T.failed };
  }
  if (state.view !== "record" || rec.mode !== "video") return;
  if (got.error) rec.targetError = got.error;
  else {
    rec.targets = got;
    const first = got.windows.find((w) => w.id === got.auto) || got.windows.find((w) => w.meeting);
    if (first) {
      rec.pick = { video: "window", window: first.id };
      flashTarget(rec.pick);   // 골라 둔 것이 어느 창인지 보인다
    }
  }
  renderTargets();
}

function flashTarget(pick) {   // 고른 것의 둘레를 실제 화면에서 잠깐 깜빡인다. 할 수 있는 녹화 도구만. 답은 기다리지 않는다
  if (!pick || !rec.targets || !rec.targets.flash) return;
  post("/api/record/flash", pick).catch(() => {});
}

function pickedWindow() {
  const p = rec.pick, t = rec.targets;
  return p && p.video === "window" && t ? t.windows.find((w) => w.id === p.window) : null;
}

function pickedApp() {   // 고른 화면이 속한 앱 (소리를 그 앱만으로 좁힐 때 쓴다)
  const w = pickedWindow();
  if (w) return { bundle: w.bundle, name: w.app };
  const p = rec.pick;
  return p && p.video === "app" && rec.targets ? rec.targets.apps.find((a) => a.bundle === p.app) || null : null;
}

function targetCards() {   // 화면 포함일 때만: 찍을 것과 소리의 범위
  const t = rec.targets;
  if (rec.targetError) return [el("p", { class: "notice bad" }, rec.targetError), el("p", {}, el("a", { href: "#/setup" }, T.setup.link))];
  if (!t) return [el("p", { class: "soft", role: "status" }, T.rec.loadingTargets)];
  const same = (a, b) => a && b && a.video === b.video && a.window === b.window && a.app === b.app && a.display === b.display;
  const choose = (pick) => {   // 이미 고른 것을 다시 눌러도 깜빡인다
    const changed = !same(rec.pick, pick);
    rec.pick = pick;
    flashTarget(pick);
    if (changed) renderTargets();
  };
  const row = (pick, main, sub, badge) => el("label", { class: "radio target" },
    el("input", { type: "radio", name: "target", checked: same(rec.pick, pick), onclick: () => choose(pick) }),
    el("span", {}, el("strong", {}, main, badge && el("span", { class: "badge todo" }, badge)), sub && el("span", { class: "hint" }, sub)));
  const group = (title, help, rows, empty) => el("section", { class: "card" }, el("div", { class: "card-head" }, el("strong", {}, title)),
    el("p", { class: "hint" }, help), rows.length ? el("div", { class: "radios" }, rows) : el("p", { class: "soft" }, empty));
  const w = pickedWindow(), app = pickedApp();
  const perApp = t.per_app !== false;   // Windows의 녹화 도구는 앱 하나의 화면·소리만 담지 못한다: 그 두 묶음을 그리지 않는다
  if (!app || !perApp) rec.sound = "all";
  return [
    el("p", { class: "hint" }, T.rec.chooseIntro),
    t.flash && el("p", { class: "hint" }, T.rec.flashHint),
    t.problems.length > 0 && el("div", { class: "notice" }, el("p", {}, T.rec.ruleProblems), el("ul", {}, t.problems.map((p) => el("li", {}, p)))),
    group(T.rec.window, T.rec.windowHelp, t.windows.map((x) => row({ video: "window", window: x.id }, x.title,
      [x.app, !x.on_screen && T.rec.hidden].filter(Boolean).join(" · "), x.meeting && T.rec.recommended)), T.rec.noWindows),
    perApp && group(T.rec.app, T.rec.appHelp, t.apps.map((a) => row({ video: "app", app: a.bundle }, a.name, null, a.meeting && T.rec.recommended)), T.rec.noWindows),
    group(T.rec.display, T.rec.displayHelp, t.displays.map((d) => row({ video: "display", display: d.id },
      T.rec.displayName(d.main, d.width, d.height))), T.rec.noDisplays),
    perApp && el("section", { class: "card" }, el("div", { class: "card-head" }, el("strong", {}, T.rec.sound)),
      el("div", { class: "radios" },
        el("label", { class: "radio" }, el("input", { type: "radio", name: "sound", checked: rec.sound === "all", onchange: () => { rec.sound = "all"; } }),
          el("span", {}, el("strong", {}, T.rec.soundAll), el("span", { class: "hint" }, T.rec.soundAllHelp))),
        el("label", { class: "radio" }, el("input", { type: "radio", name: "sound", disabled: !app, checked: rec.sound === "app", onchange: () => { rec.sound = "app"; } }),
          el("span", {}, el("strong", {}, app ? T.rec.soundApp(app.name) : T.rec.soundAppNone), el("span", { class: "hint" }, T.rec.soundAppHelp))))),
    w && w.why === "title" && el("p", { class: "notice" }, T.rec.browserTab),
  ];
}

function renderTargets() {
  const o = state.options.recording, d = recOptions(), video = rec.mode === "video", masters = state.options.masters;
  hidePlayer();
  $("head").replaceChildren(back(), el("h1", {}, T.rec.newTitle), el("p", { class: "meta" }, T.rec.newIntro));
  if (!o || !o.available) return $("panel").replaceChildren(el("article", { class: "settings" }, el("p", { class: "notice" }, T.rec.unavailable)));
  const mode = (value, text) => el("label", { class: "radio" },
    el("input", { type: "radio", name: "rec-mode", checked: rec.mode === value, onchange: () => openRecord(value) }),
    el("span", {}, el("strong", {}, text[0]), el("span", { class: "hint" }, text[1])));
  const pick = (label, rows, picked, change) => el("label", { class: "field" }, el("span", {}, label),
    el("select", { onchange: (e) => change(e.target.value) }, rows.map(([v, text]) => el("option", { value: v, selected: v === picked }, text))));
  fill($("panel"), el("article", { class: "settings targets" },
    el("section", { class: "card" }, el("div", { class: "card-head" }, el("strong", {}, T.rec.what)),
      el("div", { class: "radios" }, mode("audio", T.rec.whatAudio), mode("video", T.rec.whatVideo))),
    video && targetCards(),
    canCheck() && el("section", { class: "card", id: "rec-check" }, checkBox()),
    el("section", { class: "card" }, el("div", { class: "card-head" }, el("strong", {}, T.rec.options)),
      el("label", { class: "field wide" }, el("span", {}, T.rec.name),
        el("input", { type: "text", id: "rec-name", maxlength: "80", value: d.name, placeholder: T.title.placeholder, spellcheck: "false", autocomplete: "off",
          oninput: (e) => { d.name = e.target.value; }, onkeydown: (e) => e.key === "Enter" && !(video && !rec.pick) && startPicked() })),
      el("div", { class: "fields" },
        el("label", { class: "field" }, el("span", {}, T.proj.place), placeSelect(lastPlace(), (p) => { keepPlace(p); renderTargets(); })),
        pick(T.rec.thenLabel, Object.entries(T.rec.then), d.then, (v) => { d.then = v; }),
        pick(T.run.terms, [["", T.run.noTerms], ...masters.map((n) => [n, n])], d.terms, (v) => { d.terms = v; }),
        !masters.length && el("a", { class: "hint", href: "#/terms" }, T.terms.makeLink)),
      !canCheck() && [el("label", { class: "check" }, el("input", { type: "checkbox", id: "rec-mic", checked: d.mic, disabled: !!(rec.inputs && rec.inputs.inputs && !rec.inputs.inputs.length),
        onchange: (e) => { d.mic = e.target.checked; renderInput(); } }), el("span", {}, T.rec.useMic)),
      el("div", { id: "rec-input", class: "rec-input" }, inputBox())]),
    el("div", { class: "buttons" },
      el("button", { type: "button", class: "primary", disabled: video && !rec.pick, onclick: startPicked }, T.rec.start),
      video && el("button", { type: "button", onclick: loadTargets }, T.rec.again),
      el("a", { href: state.id ? `#/m/${state.id}` : "#/" }, T.rec.cancel)),
    el("p", { class: "hint" }, T.rec.tell),
    rec.note && el("p", { class: "settings-note", role: "status" }, rec.note)));
}

async function startPicked() {
  const video = rec.mode === "video", app = video ? pickedApp() : null;
  const choice = video ? { ...rec.pick } : { video: "none" };
  if (video && rec.sound === "app" && app) Object.assign(choice, { audio: "app", audio_app: app.bundle });
  await startRecording(choice);
  if (state.view === "record") renderTargets();   // 시작하지 못했으면 까닭을 여기에 보여 준다
}

// --- 준비 화면: 권한 세 단계 (Windows는 두 단계: PC 소리를 녹음하는 데 묻지 않는다) ---

async function routeSetup() {
  clearTimeout(rec.setupTimer);
  if (!rec.setup) renderSetup();
  rec.setup = await api("/api/setup").catch(() => rec.setup);
  if (state.view !== "setup") return;
  renderSetup();
  rec.setupTimer = setTimeout(routeSetup, 2000);   // 설정 화면에서 켜고 돌아오면 스스로 알아챈다
}

async function setupDo(path, data) {
  rec.setupNote = "";
  const got = await post(path, data).catch(() => ({ error: T.failed }));
  if (got.error) rec.setupNote = got.error;
  else rec.setup = got;
  renderSetup();
}

function setupInput(s) {   // 지금 macOS의 기본 입력. 가상 장치면 알린다
  const got = s.inputs, list = got && got.inputs;
  const now = list && (list.find((x) => x.id === got.default) || list[0]);
  return now && [el("p", { class: "hint" }, T.setup.inputNow(inputLabel(now, got.default))), now.virtual && el("p", { class: "notice" }, T.rec.inputVirtual)];
}

// 지금 할 단계: 1 화면 권한 → 2 마이크(아직 묻지 않았을 때만. 건너뛸 수 있다) → 3 시험 녹음 → 0 다 됨. -1은 모름.
// 적어 둔 위치가 아니라 지금의 권한 상태에서 정한다: macOS가 앱을 다시 열게 해도 맞는 단계에서 잇는다.
function setupStepNow(s) {
  const p = s.permissions, t = s.trial || {};
  if (!("screen" in p)) return -1;
  if (p.screen !== "granted") return 1;
  if (p.mic === "unasked") return 2;
  return t.state === "done" && t.ok ? 0 : 3;
}

// 앱(껍데기) 안에서 볼 때만: 앱에 시킬 수 있는 일 (다시 열기, 업데이트)
function shellAsk(command) {
  const shell = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.scribe;
  return shell ? () => shell.postMessage({ command }) : null;
}

// 1단계가 「안 됨」일 때 이전 권한 기록에 대해 보일 것 (Mac). 일반 앱에는 없는 버튼이라 필요한 때에만 보인다:
// 이 실행에서 한 번 켜러 갔다 왔는데도 「안 됨」일 때. 앱은 설정의 목록을 읽지 못하므로 이것이 알 수 있는 가장 가까운 신호다
function setupStale(s, host) {
  const asked = (s.asked || []).includes("screen"), forgot = (s.forgot || []).includes("screen");
  if (forgot) return [el("p", { class: "notice", role: "status" }, T.setup.forgot(host))];   // 지웠다: 다음에 할 일을 말한다
  if (!asked) return [];
  if (!s.forget) return [el("p", { class: "notice" }, T.setup.stale(host))];   // 이 화면을 연 앱을 모른다: 손으로 지우는 방법만 말한다
  return [el("p", { class: "notice" }, T.setup.staleFix(host)),
    el("div", { class: "buttons" }, el("button", { type: "button", disabled: !!s.asking, onclick: () => forgetScreen(host) }, T.setup.forget))];
}

// 바로 지우지 않고 묻는다: 무엇이 지워지는지, 지운 뒤 무엇을 해야 하는지, 무엇이 그대로인지
async function forgetScreen(host) {
  if (await askYes(T.setup.forgetTitle, T.setup.forgetText(host), T.setup.forgetYes)) await setupDo("/api/setup/forget", { kind: "screen" });
}

function renderSetup() {
  const s = rec.setup;
  hidePlayer();
  $("head").replaceChildren(back(), el("h1", {}, T.setup.title), el("p", { class: "meta" }, T.setup.intro));
  if (!s) return $("panel").replaceChildren(message(T.loading));
  const p = s.permissions, known = "screen" in p, host = s.host ? T.setup.named(s.host) : T.setup.thisApp;
  const badge = (ok, text) => el("span", { class: "badge " + (ok ? "stage-minutes" : "todo") }, text);
  const now = setupStepNow(s), reopen = shellAsk("relaunch"), update = shellAsk("update");
  const win = !!state.options && state.options.platform === "win";   // 1단계 카드가 없다. 카드의 번호는 글이 정한다
  const step = (n, title, mark, ...body) => el("section", { class: "card step" + (now === n ? " now" : now > 0 && n > now ? " later" : "") },
    el("div", { class: "card-head" }, el("strong", {}, title), mark), ...body);
  const trial = s.trial || {};
  const asked = (s.asked || []).includes("screen");
  const track = (label, db, missing) => el("li", {}, `${label}: `,
    db === null || db === undefined ? missing : db > -60 ? T.setup.heard(Math.round(db)) : T.setup.silent);
  $("panel").replaceChildren(el("article", { class: "settings" },
    rec.setupNote && el("p", { class: "notice" }, rec.setupNote),
    !s.recorder && el("p", { class: "notice bad" }, T.setup.noRecorder),
    s.recorder && !known && el("p", { class: "notice" }, T.setup.unknown),
    now === 0 && el("section", { class: "card step ready" }, el("div", { class: "card-head" }, el("strong", {}, T.setup.ready)),
      el("p", {}, T.setup.readyHelp),
      el("div", { class: "buttons" }, el("button", { type: "button", class: "primary", onclick: () => { location.hash = state.id ? `#/m/${state.id}` : "#/"; } }, T.setup.start))),
    !win && step(1, T.setup.screen, known && badge(p.screen === "granted", p.screen === "granted" ? T.setup.on : T.setup.off),
      el("p", { class: "hint" }, T.setup.screenWhy),
      known && p.screen !== "granted" && [el("ol", { class: "trial" }, T.setup.screenSteps(host).map((line) => el("li", {}, line))),
        el("div", { class: "buttons" }, el("button", { type: "button", class: "primary", disabled: !!s.asking, onclick: () => setupDo("/api/setup/ask", { kind: "screen" }) },
          asked ? T.setup.openSettings : T.setup.go),
          s.reveal && el("button", { type: "button", onclick: () => setupDo("/api/setup/reveal", {}) }, T.setup.reveal),
          s.asking === "screen" && el("span", { class: "hint" }, T.setup.asking)),
        asked && el("p", { class: "hint" }, T.setup.askedScreen),
        ...setupStale(s, host),
        reopen && el("div", { class: "buttons" }, el("button", { type: "button", onclick: reopen }, T.setup.reopen))]),
    step(2, T.setup.mic, known && badge(p.mic === "granted", p.mic === "granted" ? T.setup.on : p.mic === "denied" ? T.setup.off : p.mic === "nodevice" ? T.setup.noDevice : T.setup.unasked),
      el("p", { class: "hint" }, T.setup.micWhy),
      known && p.mic !== "nodevice" && setupInput(s),
      known && p.mic !== "granted" && [p.mic === "denied" && el("p", {}, T.setup.micHow(host)), p.mic === "nodevice" && el("p", {}, T.setup.micNone),
        el("div", { class: "buttons" }, el("button", { type: "button", disabled: !!s.asking, onclick: () => setupDo("/api/setup/ask", { kind: "mic" }) },
          p.mic === "denied" ? T.setup.openSettings : p.mic === "nodevice" ? T.setup.openSound : T.setup.askMic),
          s.asking === "mic" && el("span", { class: "hint" }, T.setup.asking))]),
    step(3, T.setup.trial, trial.state === "done" && badge(trial.ok, trial.ok ? T.setup.on : T.setup.off),
      el("p", { class: "hint" }, T.setup.trialWhy),
      el("div", { class: "buttons" },
        el("button", { type: "button", disabled: !known || p.screen !== "granted" || trial.state === "running", onclick: () => setupDo("/api/setup/trial") }, T.setup.tryIt),
        trial.state === "running" && el("span", { class: "hint", role: "status" }, T.setup.trying)),
      trial.state === "done" && (trial.error ? el("p", { class: "notice bad" }, T.setup.trialFailed(trial.error))
        : el("ul", { class: "trial" }, track(T.rec.system, trial.system, T.setup.noTrack), track(T.rec.mic, trial.mic, T.setup.noMicTrack),
          !trial.ok && el("li", { class: "soft" }, T.setup.trialHelp)))),
    el("section", { class: "card step" }, el("div", { class: "card-head" }, el("strong", {}, T.setup.models)),
      el("p", {}, T.setup.whisper(s.models.transcribe.present, s.program, s.models.transcribe.name)),
      el("p", {}, T.setup.brain(state.brain && state.brain.ready ? modelText(state.brain.label) : null), " ", el("a", { href: "#/settings" }, T.model.setup))),
    s.version && el("p", { class: "soft" }, T.setup.version(s.version)),
    update && el("div", { class: "buttons" }, el("button", { type: "button", onclick: update }, T.setup.update))));
}

// 처음 연 사람: 회의가 없고 녹화 권한이 없거나 마이크를 아직 묻지 않았으면 준비 화면이 첫 화면이다 (무엇부터 할지 보여 준다).
// 보기만 하고 macOS에 묻지는 않는다. 마이크를 이미 정한(허용·거절) 사람은 다시 데려오지 않는다.
// Windows에는 그런 권한 상태가 없어, 시험 녹음을 한 번도 하지 않은 사람을 데려온다(tried. Mac에서는 null이다).
async function firstRun() {
  const s = await api("/api/setup").catch(() => null);
  if (!s || !("screen" in s.permissions)) return false;
  rec.setup = s;
  return s.permissions.screen !== "granted" || s.permissions.mic === "unasked" || s.tried === false;
}

// --- 저장 위치와 이 PC의 기본값 (설정 화면 아래쪽) ---

function movingJob() {
  const j = rec.places && rec.places.job;
  return j && (j.state === "queued" || j.state === "running") ? j : null;
}

function renderPlaces() {
  const box = $("places"), p = rec.places;
  if (!box || !p) return;
  const job = movingJob();
  const place = (kind) => {
    const now = p[kind].dir, fixed = kind === "data" && p.data.fixed;
    const mode = el("select", { id: `place-mode-${kind}` },
      [["move", T.places.move], ["use", T.places.use]].map(([v, t]) => el("option", { value: v, selected: (now ? "move" : "use") === v }, t)));
    return el("section", { class: "card place" },
      el("div", { class: "card-head" }, el("strong", {}, T.places.kinds[kind][0]), el("span", { class: "soft" }, T.places.kinds[kind][1])),
      el("code", {}, now || T.places.unset),
      kind === "recording" && p.recording.search.map((dir) => el("p", { class: "hint" }, T.places.alsoLooks(dir))),
      kind === (p.library.dir ? "library" : "recording") && p.mixed > 0 && el("div", { class: "notice", id: "tidy" }, el("p", {}, T.places.mixed(p.mixed)),
        el("div", { class: "buttons" }, el("button", { type: "button", disabled: !!job, onclick: tidyPlaces }, T.places.tidy))),
      fixed ? el("p", { class: "hint" }, T.places.fixed)
        : el("details", { class: "in-place" }, el("summary", {}, T.places.change),
            el("label", { class: "field wide" }, el("span", {}, T.places.newPath),
              el("input", { type: "text", id: `place-path-${kind}`, spellcheck: "false", placeholder: T.places.pathExample })),
            now && el("label", { class: "field" }, el("span", {}, T.places.how), mode),
            el("p", { class: "hint" }, T.places.help),
            el("div", { class: "buttons" }, el("button", { type: "button", disabled: !!job, onclick: () => changePlace(kind, !!now) }, T.places.apply))),
      rec.placeNote[kind] && el("div", { class: "notice" + (rec.placeNote[kind].bad ? " bad" : ""), role: "status" }, el("p", {}, rec.placeNote[kind].text),
        rec.placeNote[kind].names && el("ul", {}, rec.placeNote[kind].names.map((n) => el("li", {}, n)))));
  };
  const o = state.options, r = o.recording || {}, a = o.app || {};
  const select = (id, label, rows, picked) => el("label", { class: "field" }, el("span", {}, label),
    el("select", { id, onchange: savePrefs }, rows.map(([v, t]) => el("option", { value: v, selected: v === picked }, t))));
  fill(box,
    el("h2", {}, T.places.title), el("p", { class: "meta" }, T.places.intro),
    job && el("div", { class: "working-row" }, el("progress", percent(job) === null ? {} : { max: "100", value: String(percent(job)) }),
      el("span", { class: "working-text", role: "status" }, T.places.moving(job.title, percent(job)))),
    place("data"), place("library"), place("recording"),
    el("h2", {}, T.prefs.title), el("p", { class: "meta" }, T.prefs.intro),
    el("div", { class: "fields" },
      select("pref-then", T.rec.thenLabel, Object.entries(T.rec.then), r.then || "none"),
      select("pref-terms", T.run.terms, [["", T.run.noTerms], ...o.masters.map((n) => [n, n])], o.masters.includes(r.terms) ? r.terms : ""),
      select("pref-ollama", T.prefs.ollama, Object.entries(T.prefs.ollamaChoices), a.stop_ollama || "ask")),
    el("label", { class: "check" }, el("input", { type: "checkbox", id: "pref-updates", checked: a.check_updates !== false, onchange: savePrefs }), el("span", {}, T.prefs.updates)),
    el("p", { class: "meta" }, T.prefs.updatesHelp),
    el("p", { class: "settings-note", role: "status" }, rec.prefNote),
    state.options.recording && state.options.recording.available && [el("h2", {}, T.prefs.setup), el("p", { class: "meta" }, T.prefs.setupHelp),
      el("p", {}, el("a", { href: "#/setup" }, T.setup.link))]);
}

async function tidyPlaces(e) {   // 달별 폴더 밖에 있는 회의들을 <연-월>/<이름>/으로
  const kind = rec.places.library.dir ? "library" : "recording";
  e.target.disabled = true;
  const got = await post("/api/locations/tidy", {}).catch(() => ({ error: T.failed }));
  if (got.error) rec.placeNote[kind] = { bad: true, text: got.error };
  else {
    rec.places = got;
    const done = got.moved > 0 ? T.places.tidied(got.moved) : "";
    rec.placeNote[kind] = got.left.length ? { bad: true, text: [done, T.places.tidyLeft].filter(Boolean).join(" "), names: got.left } : { text: done };
    await refresh();
  }
  renderPlaces();
}

async function changePlace(kind, canMove) {
  const path = $(`place-path-${kind}`).value.trim();
  const mode = canMove ? $(`place-mode-${kind}`).value : "use";
  rec.placeNote[kind] = null;
  const got = await post("/api/locations", { kind, path, mode }).catch(() => ({ error: T.failed }));
  if (got.error) rec.placeNote[kind] = { bad: true, text: got.conflicts ? T.places.conflict : got.error, names: got.conflicts };
  else {
    rec.places = got;
    if (movingJob()) {
      rec.moving = kind;
      watchPlaces();
    } else {
      rec.placeNote[kind] = { text: T.places.switched };
      await afterPlaces();
    }
  }
  renderPlaces();
}

async function afterPlaces() {   // 읽는 곳이 바뀌었다: 회의 목록과 고를 수 있는 것을 다시 받는다
  state.options = await api("/api/options").catch(() => state.options);
  rec.opts = null;
  await refresh();
  renderRecord();
}

function watchPlaces() {
  clearTimeout(rec.placeTimer);
  rec.placeTimer = setTimeout(async () => {
    rec.places = await api("/api/locations").catch(() => rec.places);
    const job = rec.places.job;
    if (movingJob()) watchPlaces();
    else if (job && rec.moving) {
      rec.placeNote[rec.moving] = job.state === "done" ? { text: T.places.moved(job.done || 0, (job.total || 0) - (job.done || 0)) }
        : { bad: true, text: T.places.moveFailed, names: job.tail };
      rec.moving = null;
      await afterPlaces();
    }
    renderPlaces();
  }, 1000);
}

async function savePrefs() {
  const focused = document.activeElement && document.activeElement.id;   // 다시 그려도 고르던 칸에 머문다
  const got = await post("/api/settings", { then: $("pref-then").value, terms: $("pref-terms").value, stop_ollama: $("pref-ollama").value, check_updates: $("pref-updates").checked })
    .catch(() => ({ error: T.failed }));
  rec.prefNote = got.error || T.prefs.saved;
  if (!got.error) {
    Object.assign(state.options, got);
    rec.opts = null;
    renderRecord();
    checkUpdate();   // 켜거나 끈 것을 바로 따른다
  }
  renderPlaces();
  if (focused && $(focused)) $(focused).focus();
}
