// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// 화면. 로직은 서버에 두고, 여기서는 서버가 준 것을 그리기만 한다. 밖에서 받아 오는 것은 없다.
"use strict";
const T = window.TEXT;
const $ = (id) => document.getElementById(id);
const state = { meetings: [], id: null, tab: null, detail: null, audio: "none", seek: null, poll: null, paragraphs: [],
  options: { masters: [], library: false, defaults: {}, people: [], recording: null, app: {} }, timer: null, shown: "", refused: "",
  brain: null, draft: null, modelNote: "", stopAt: null, said: {}, terms: null };   // said: 탭마다 방금 한 일을 알리는 글

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) node.append(child);
  }
  return node;
}

function clock(t) {
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = Math.floor(t % 60);
  const two = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

function runTime(m) {   // 녹화 파일의 길이. 이 PC에 녹화가 없으면 받아쓰기(자막)의 끝
  return m.length ?? m.duration ?? null;
}

function fileSize(bytes) {   // 1000 단위(Finder·탐색기의 크기와 같게): 980 KB, 45 MB, 1.2 GB
  if (bytes < 1e6) return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
  if (bytes < 1e9) return `${bytes < 1e7 ? (bytes / 1e6).toFixed(1) : Math.round(bytes / 1e6)} MB`;
  return `${(bytes / 1e9).toFixed(1)} GB`;
}

function wallClock(at) {   // 벽시계의 시각만: 초까지 (걸린 시간을 볼 때 쓴다). at: ISO 글자나 초 단위 숫자
  const d = new Date(typeof at === "number" ? at * 1000 : at);
  return Number.isNaN(d.getTime()) ? "" : new Intl.DateTimeFormat(T.locale, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(d);
}

function lastRun(run) {   // 마지막으로 돌린 일: 언제 시작해 언제 끝났고 얼마나 걸렸나
  if (!run) return null;
  const day = new Intl.DateTimeFormat(T.locale, { month: "long", day: "numeric" }).format(new Date(run.started));
  return el("p", { class: "meta run-meta" }, T.lastRun.line(T.lastRun.kind[run.kind] || T.lastRun.kind.other, T.lastRun.state[run.state] || run.state,
    day, wallClock(run.started), wallClock(run.ended), T.lastRun.took(run.seconds)));
}

function when(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime()) || d.getFullYear() < 1990) return "";
  return new Intl.DateTimeFormat(T.locale, { month: "long", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit" }).format(d);
}

function renderLang() {   // 화면 언어(창 오른쪽 위). 고르면 이 PC에 적어 두고 화면을 다시 읽는다: 글자 파일은 서버가 골라 넣는다
  const box = $("lang"), now = state.options.language;
  if (!now) return;
  box.replaceChildren(...(state.options.languages || []).map(([code, name]) => el("option", { value: code, lang: code }, name)));
  box.value = now;
  box.setAttribute("aria-label", T.lang.label);
  box.title = T.lang.label;
  box.hidden = false;
  box.onchange = async () => {
    const done = await post("/api/settings", { language: box.value }).catch(() => ({ error: T.failed }));
    if (done.error) box.value = now;
    else location.reload();
  };
}

async function api(path, options) {
  const answer = await fetch(path, options);
  if (answer.status === 403) {
    locked();
    throw new Error("locked");
  }
  if (!answer.ok && answer.status !== 409) throw new Error(String(answer.status));
  return answer.json();
}

function post(path, data) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });
}

function activeJob(m) {
  return m && m.job && (m.job.state === "queued" || m.job.state === "running") ? m.job : null;
}

function percent(job) {
  return job.total && job.done !== null && job.done !== undefined ? Math.min(100, Math.floor((100 * job.done) / job.total)) : null;
}

function message(title, help) {
  return el("div", { class: "empty" }, el("p", { class: "empty-title" }, title), help && el("p", {}, help));
}

function back() {   // 회의가 아닌 화면의 머리에 둔다: 보던 회의로, 없으면 처음 화면으로
  return el("a", { class: "back", href: state.id ? `#/m/${state.id}` : "#/" }, T.back);
}

function offline(now) {
  const box = $("offline");
  if (!box || box.hidden === !now) return;
  box.hidden = !now;
  box.textContent = now ? T.offline : "";
  renderBar();
}

function locked() {
  clearInterval(state.poll);
  document.body.classList.remove("side-open");
  $("app").replaceChildren(message(T.locked, T.lockedHelp));
}

// --- 좁은 창 ---
// 폭이 모자라면 왼쪽 칸은 「메뉴」로 여는 서랍이 되고 본문이 창 전체를 쓴다. 넓은 창에서는 아래의 것이 모두 보이지 않는다.
// 폭은 app.css와 같아야 한다 (tests/test_app_layout.py)

const narrow = window.matchMedia("(max-width: 859px)");

function scroller() {   // 구르는 칸. 좁은 창에서는 제목 줄까지 함께 굴러간다
  return narrow.matches ? $("main") : $("panel");
}

function toTop() {   // 다시 그린 본문의 처음으로. 좁은 창에서 제목을 지나 읽던 중이면 탭 줄이 위에 붙는 자리까지만
  const main = $("main"), tabs = document.querySelector("#head .tabs-row");
  $("panel").scrollTop = 0;
  if (tabs) main.scrollTop = Math.min(main.scrollTop, $("panel").offsetTop - $("screen").offsetHeight - tabs.offsetHeight);
}

function openSide(at) {   // at: 그 칸이 보이는 자리에서 연다. 없으면 지금 회의
  state.barNote = null;
  document.body.classList.add("side-open");
  $("bar-menu").setAttribute("aria-expanded", "true");
  for (const id of ["bar", "bar-note", "main", "lang"]) $(id).inert = true;   // 가려진 것으로 초점이 가지 않게
  $("side-close").focus({ preventScroll: true });
  $("side").scrollTop = 0;
  const to = at ? $(at) : document.querySelector("#meetings .meeting.on");
  if (to && to.getBoundingClientRect().bottom > window.innerHeight) to.scrollIntoView({ block: "center" });
  renderBar();
}

function closeSide() {
  if (!document.body.classList.contains("side-open")) return;
  if (openMenu) openMenu.close();
  document.body.classList.remove("side-open");
  $("bar-menu").setAttribute("aria-expanded", "false");
  for (const id of ["bar", "bar-note", "main", "lang"]) $(id).inert = false;
  $("bar-menu").focus({ preventScroll: true });
}

function tellBar(text, at) {   // 왼쪽 칸의 at에 뜬 글. 서랍이 닫혀 있으면 막대 아래에도 보인다. 서랍을 열거나 화면을 옮기면 내려간다
  state.barNote = text && !document.body.classList.contains("side-open") ? [text, at] : null;
  renderBar();
}

function goTelling(hash, text, at) {   // 앱이 스스로 화면을 옮긴다(가져온 회의로). text가 있으면 옮긴 뒤에도 막대 아래에 남는다: 사용자가 옮긴 것이 아니다
  if (location.hash === hash) return;
  state.barAfter = text ? [text, at] : null;
  location.hash = hash;
}

function renderBar() {   // 위 막대: 녹화 중이면 걸린 시간, 아래 한 줄에는 왼쪽 칸에만 뜨는 알림 (급한 것이 먼저)
  const box = $("bar-rec"), note = $("bar-note"), o = state.options.recording;
  if (!box) return;
  const live = $("record").querySelector(".rec-live"), text = live ? live.querySelector("strong").textContent : T.rec.newTitle;
  box.hidden = !live && !(o && o.available);
  box.classList.toggle("live", !!live);
  if (!box.firstChild) box.append(el("span", { class: "rec-dot" }), el("span"));   // 1초마다 새로 만들면 누르는 도중에 사라진다
  if (box.lastChild.textContent !== text) box.lastChild.textContent = text;
  const seen = (which) => live && [...live.querySelectorAll(which)].find((p) => !p.hidden && p.textContent);
  const alert = seen(".rec-ending") || seen(".rec-alert:not(.mic-louder)") || seen(".mic-louder, .rec-muted");   // 한 줄뿐이다: 곧 끝난다는 것, 잘못된 것, 알아 둘 것의 차례
  const [say, at] = !$("offline").hidden ? [T.offline, "offline"] : alert ? [alert.textContent, "record"] : state.barNote || ["", ""];
  note.hidden = !say;
  if (note.firstElementChild.textContent !== say) note.firstElementChild.textContent = say;
  note.onclick = () => openSide(at);
}

function startBar() {
  $("bar-menu").textContent = T.side.menu;
  $("bar-menu").title = T.side.help;
  $("side-close").title = T.side.close;
  $("side-close").setAttribute("aria-label", T.side.close);
  $("bar-menu").addEventListener("click", () => openSide());
  $("bar-rec").addEventListener("click", () => (recBusy() ? openSide("record") : openRecord("audio")));
  $("side-close").addEventListener("click", closeSide);
  $("shade").addEventListener("click", closeSide);
  $("side").addEventListener("click", (e) => { if (e.target.closest('a[href^="#"]')) closeSide(); });   // 보던 회의를 다시 골라도 닫힌다(주소가 바뀌지 않는다)
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector("dialog[open]")) closeSide(); });
  narrow.addEventListener("change", closeSide);
  window.addEventListener("hashchange", () => {
    const after = state.barAfter || [""];
    state.barAfter = null;
    closeSide();
    tellBar(...after);
  });
  renderBar();
}

// --- 목록 ---

const MEETING_DRAG = "text/x-scribe-meeting";   // 회의를 프로젝트로 끌 때의 자료 꼴 (파일을 끌어다 놓는 가져오기와 섞이지 않게)

function meetingItem(m) {
  const todo = m.todo.speakers + m.todo.proposals;
  const job = activeJob(m);
  const link = el("a", { class: "meeting" + (m.id === state.id ? " on" : ""), href: `#/m/${m.id}`, "aria-current": m.id === state.id ? "page" : null,
    draggable: "true", ondragstart: (e) => { e.dataTransfer.setData(MEETING_DRAG, m.id); e.dataTransfer.effectAllowed = "move"; } },
    el("span", { class: "meeting-title" }, m.title || T.untitled),
    el("span", { class: "meeting-meta" }, [when(m.started), runTime(m) !== null && T.duration(runTime(m))].filter(Boolean).join(" · ")),
    el("span", { class: "badges" },
      job ? el("span", { class: "badge working" }, job.state === "queued" ? T.job.waiting : [T.job.short, percent(job) !== null && ` ${percent(job)}%`])
        : el("span", { class: `badge stage-${m.stage}` }, T.stage[m.stage]),
      todo > 0 && el("span", { class: "badge todo" }, T.todo(todo))));
  return el("div", { class: "meeting-wrap", oncontextmenu: (e) => { e.preventDefault(); meetingMenu(m, { x: e.clientX, y: e.clientY }); } }, link, pinButton(m),
    el("button", { type: "button", class: "item-menu" + menuOpen(`m:${m.id}`), "data-menu": `m:${m.id}`, title: T.proj.meetingMenu, "aria-label": T.proj.meetingMenu, "aria-haspopup": "menu",
      onclick: (e) => meetingMenu(m, e.currentTarget) }, "⋯"));
}

function meetingMenu(m, at) {   // 목록의 회의 줄: 「⋯」(그 아래에) 또는 우클릭(누른 자리에)
  popMenu(at, m.title || T.untitled, [
    [m.pinned ? T.proj.unpin : T.proj.pin, () => placeMeeting(m.id, { pinned: !m.pinned })],
    [T.files.open, () => openFolder(m.id)],
    [T.erase.button, async () => {
      const d = await api(`/api/meetings/${m.id}`).catch(() => null);   // 원본 녹화의 이름은 상세에만 있다
      if (d) eraseMeeting(d);
    }, "danger"],
  ]);
}

let openMenu = null;   // 펼쳐 둔 작은 메뉴 (하나만)
const menuOpen = (key) => (openMenu && openMenu.key === key ? " menu-open" : "");   // 목록을 다시 그려도 펼친 줄의 「⋯」를 보이게 둔다

function popMenu(at, label, items) {
  // 누른 자리에 펼치는 작은 메뉴. at: 단추(그 아래에 붙인다) 또는 {x, y}(우클릭한 자리).
  // 바깥을 누르거나 Esc, 창 크기·스크롤이 바뀌면 닫는다. 위·아래 화살표로 옮겨 다니고 Enter로 고른다
  // 목록은 몇 초마다 다시 그려져 「⋯」 단추가 새 것으로 바뀐다. 그래서 단추를 붙잡지 않고 그 이름표(data-menu)로 지금의 단추를 찾는다
  const tag = at instanceof Element ? at.dataset.menu || null : null;
  if (openMenu) {
    const again = at instanceof Element && (openMenu.opener === at || (tag && openMenu.key === tag));   // 같은 「⋯」를 다시 누르면 닫기만 한다
    openMenu.close();
    if (again) return;
  }
  const opener = at instanceof Element ? at : document.activeElement;
  const current = () => (tag && document.querySelector(`[data-menu="${CSS.escape(tag)}"]`)) || opener;
  const box = el("div", { class: "popmenu", role: "menu", "aria-label": label },
    items.map(([text, run, cls]) => el("button", { type: "button", role: "menuitem", class: cls || "", onclick: () => { close(true); run(); } }, text)));
  const buttons = [...box.querySelectorAll("button")];
  const away = (e) => {
    const hit = e.target.closest ? e.target.closest("[data-menu]") : null;
    if (!box.contains(e.target) && e.target !== opener && !(tag && hit && hit.dataset.menu === tag)) close(false);
  };
  const key = (e) => {
    const i = buttons.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); close(false); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      buttons[(i + (e.key === "ArrowDown" ? 1 : buttons.length - 1)) % buttons.length].focus();
    } else if (e.key === "Tab") close(false);
  };
  const gone = () => close(false);
  function close(chosen) {
    if (openMenu !== menu) return;
    openMenu = null;
    box.remove();
    const now = current();
    if (at instanceof Element) at.classList.remove("menu-open");
    if (now && now.classList) now.classList.remove("menu-open");
    document.removeEventListener("pointerdown", away, true);
    document.removeEventListener("keydown", key, true);
    window.removeEventListener("resize", gone);
    document.removeEventListener("scroll", gone, true);
    if (!chosen && now && now.focus && document.contains(now)) now.focus({ preventScroll: true });
  }
  const menu = { close: () => close(false), opener: at, key: tag };
  openMenu = menu;
  if (at instanceof Element) at.classList.add("menu-open");   // 펼친 동안 「⋯」를 보이게 둔다
  document.body.append(box);
  const r = at instanceof Element ? at.getBoundingClientRect() : { left: at.x, right: at.x, top: at.y, bottom: at.y };
  const w = box.offsetWidth, h = box.offsetHeight, gap = 4;
  let left = at instanceof Element ? r.right - w : r.left;   // 단추면 오른쪽 끝을 맞춘다
  let top = r.bottom + (at instanceof Element ? gap : 0);
  if (top + h > window.innerHeight - 8) top = Math.max(8, (at instanceof Element ? r.top - gap : r.top) - h);   // 아래가 모자라면 위로
  left = Math.min(Math.max(8, left), window.innerWidth - w - 8);
  Object.assign(box.style, { left: `${left}px`, top: `${top}px` });
  document.addEventListener("pointerdown", away, true);
  document.addEventListener("keydown", key, true);
  window.addEventListener("resize", gone);
  document.addEventListener("scroll", gone, true);
  buttons[0].focus({ preventScroll: true });
}

function pinButton(m, withText) {   // 목록에서는 아이콘만(마우스를 올리면 보인다), 회의 머리에서는 글도 함께
  const label = m.pinned ? T.proj.unpin : T.proj.pin;
  return el("button", { type: "button", class: "pin" + (m.pinned ? " on" : "") + (withText ? " with-text" : ""), title: label,
    "aria-label": withText ? null : label, "aria-pressed": String(!!m.pinned), onclick: () => placeMeeting(m.id, { pinned: !m.pinned }) },
    pinIcon(), withText && el("span", {}, label));
}

function pinIcon() {   // 24×24 선 그림: 압정
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  for (const d of ["M9 4h6l-1 6 3 3H7l3-3z", "M12 13v7"]) {
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

// 회의 묶기: 프로젝트(가상 폴더)와 고정. 파일은 옮기지 않고 회의의 정보 파일에만 적는다.
// 왼쪽 칸: 고정 → 프로젝트 트리 → 미분류. 프로젝트도 고정한 회의도 없으면 전처럼 날짜순 목록 하나다.

// 보관할 곳(녹화·가져오기에서 지난번에 고른 것)과 접어 둔 프로젝트는 서버가 이 PC의 설정 폴더에 기억한다(/api/ui).
// 브라우저 저장소는 주소(포트)마다 따로인데, 앱은 켤 때마다 빈 포트를 골라 다시 켜면 잊어버렸다.

function closedProjects() {
  return new Set(state.closed || []);
}

function toggleProject(path) {
  const closed = closedProjects();
  closed.has(path) ? closed.delete(path) : closed.add(path);
  state.closed = [...closed];
  post("/api/ui", { closed: state.closed }).catch(() => { /* 기억하지 못해도 접고 펼치기는 된다 */ });
  renderList();
}

function lastPlace() {   // 녹화·가져오기에서 지난번에 고른 보관할 곳 (지금 없는 프로젝트면 미분류)
  const p = state.place || "";
  return p && (state.projects || []).includes(p) ? p : "";
}

function keepPlace(p) {   // 녹화와 가져오기가 같은 값을 쓴다: 한쪽에서 고르면 다른 쪽 칸도 맞춘다
  state.place = p || "";
  post("/api/ui", { place: state.place }).catch(() => { /* 기억하지 못해도 이번에는 쓴다 */ });
  const other = document.querySelector(".import-place select");
  if (other) other.value = p || "";
}

function inside(project, top) {
  return typeof project === "string" && (project === top || project.startsWith(top + "/"));
}

function dropTarget(node, onDrop) {   // 회의를 끌어다 놓을 수 있는 줄
  const has = (e) => [...e.dataTransfer.types].includes(MEETING_DRAG);
  node.addEventListener("dragover", (e) => { if (has(e)) { e.preventDefault(); node.classList.add("drop-on"); } });
  node.addEventListener("dragleave", () => node.classList.remove("drop-on"));
  node.addEventListener("drop", (e) => {
    node.classList.remove("drop-on");
    if (!has(e)) return;
    e.preventDefault();
    onDrop(e.dataTransfer.getData(MEETING_DRAG));
  });
  return node;
}

function groupHead(key, label, count, { open, onToggle, onDrop, menu }) {
  const head = el("div", { class: "group-head" },
    el("button", { type: "button", class: "group-toggle", "aria-expanded": onToggle ? String(open) : null, onclick: onToggle || null, disabled: !onToggle },
      el("span", { class: "caret", "aria-hidden": "true" }, onToggle ? (open ? "▾" : "▸") : ""),
      el("span", { class: "group-name" }, label),
      el("span", { class: "group-count" }, String(count))),
    menu && el("button", { type: "button", class: "group-menu" + menuOpen(`g:${key}`), "data-menu": `g:${key}`, title: T.proj.menu(label), "aria-label": T.proj.menu(label), "aria-haspopup": "menu",
      onclick: (e) => menu(e.currentTarget) }, "⋯"));
  head.setAttribute("data-group", key);
  if (menu) head.addEventListener("contextmenu", (e) => { e.preventDefault(); menu({ x: e.clientX, y: e.clientY }); });
  return onDrop ? dropTarget(head, onDrop) : head;
}

function projectNode(path, closed, depth) {
  const all = state.projects || [];
  const kids = all.filter((p) => p.startsWith(path + "/") && !p.slice(path.length + 1).includes("/"));
  const here = state.meetings.filter((m) => !m.pinned && m.project === path);
  const count = state.meetings.filter((m) => !m.pinned && inside(m.project, path)).length;
  const open = !closed.has(path), name = path.split("/").pop();
  return el("div", { class: "group" },
    groupHead(path, name, count, { open, onToggle: () => toggleProject(path), onDrop: (id) => placeMeeting(id, { project: path }),
      menu: (at) => projectMenu(path, at) }),
    open && el("div", { class: "group-body" },
      kids.map((p) => projectNode(p, closed, depth + 1)), here.map(meetingItem)));
}

function renderList() {
  const ms = state.meetings, projects = state.projects || [];
  const add = el("button", { type: "button", class: "link side-add", onclick: () => newProject("") }, T.proj.add);
  const head = el("div", { class: "side-head" }, el("h2", { class: "side-label" }, T.meetings), add);
  if (!projects.length && !ms.some((m) => m.pinned)) {
    $("meetings").replaceChildren(head, ...(ms.length ? ms.map(meetingItem) : [el("p", { class: "side-empty" }, T.noMeetings)]));
    return;
  }
  const closed = closedProjects(), pinned = ms.filter((m) => m.pinned), loose = ms.filter((m) => !m.pinned && !m.project);
  const fixed = (key, label, list, onDrop) => {   // 「고정」과 「미분류」: 프로젝트처럼 접고 펼친다(메뉴는 없다). 접은 것은 프로젝트 이름과 겹치지 않는 열쇠로 기억한다
    const open = !closed.has("\u0000" + key);
    return el("div", { class: "group" },
      groupHead(key, label, list.length, { open, onToggle: () => toggleProject("\u0000" + key), onDrop }),
      open && el("div", { class: "group-body plain" }, list.map(meetingItem)));
  };
  $("meetings").replaceChildren(head,
    ...(pinned.length ? [fixed("pinned", T.proj.pinned, pinned, (id) => placeMeeting(id, { pinned: true }))] : []),
    ...projects.filter((p) => !p.includes("/")).map((p) => projectNode(p, closed, 0)),
    fixed("unsorted", T.proj.unsorted, loose, (id) => placeMeeting(id, { project: "" })));
}

async function openFolder(id) {   // 그 회의의 폴더를 탐색기·Finder로 연다
  const got = await post(`/api/meetings/${id}/reveal`, {}).catch(() => ({ error: T.failed }));
  if (got.error) showProjectNote(got.error);
}

async function placeMeeting(id, change) {   // 회의를 프로젝트에 둔다 · 고정한다. 목록과 보던 회의의 머리를 맞춘다
  const done = await post(`/api/meetings/${id}/place`, change).catch(() => ({ error: T.failed }));
  if (done.error) return void showProjectNote(done.error);
  const listed = state.meetings.find((m) => m.id === id);
  if (listed) Object.assign(listed, { project: done.project, pinned: done.pinned });
  if (state.detail && state.detail.id === id) Object.assign(state.detail, { project: done.project, pinned: done.pinned });
  if (done.project && !(state.projects || []).includes(done.project)) await loadProjects();
  renderList();
  if (state.detail && state.detail.id === id && state.view === "meeting") renderHead();
}

async function loadProjects() {
  const got = await api("/api/projects").catch(() => null);
  if (!got || !got.projects) return;
  const changed = JSON.stringify(got.projects) !== JSON.stringify(state.projects || []);
  state.projects = got.projects;
  if (state.place === undefined) {   // 처음 읽을 때만: 그 뒤로는 화면에서 고른 것이 앞선다(보내는 중인 값을 덮지 않게)
    state.place = got.place || "";
    state.closed = got.closed || [];
    if (state.closed.length) renderList();
  }
  if (changed && state.options && $("import")) renderImportBox();   // 「보관할 곳」 칸의 목록을 맞춘다
}

async function changeProjects(change) {
  const done = await post("/api/projects", change).catch(() => ({ error: T.failed }));
  if (done.error) return done.error;
  state.projects = done.projects;
  await refresh();
  const d = state.detail, now = d && state.meetings.find((m) => m.id === d.id);
  if (now) Object.assign(d, { project: now.project, pinned: now.pinned });
  if (d && state.view === "meeting" && !state.renaming) renderHead();   // 「보관할 곳」 칸의 목록과 값을 맞춘다
  return "";
}

function showProjectNote(text) {   // 목록 아래에 잠깐 알린다(제목 바꾸기처럼 따로 둘 자리가 없다)
  const note = $("project-note") || el("p", { id: "project-note", class: "rec-alert", role: "alert" });
  note.textContent = text;
  $("meetings").append(note);
  tellBar(text, "meetings");
  setTimeout(() => {
    note.remove();
    if (state.barNote && state.barNote[1] === "meetings") tellBar("");
  }, 6000);
}

function askName(title, value, help) {   // 이름을 묻는 작은 창 → 적은 것 또는 null(취소)
  return new Promise((resolve) => {
    const input = el("input", { type: "text", value: value || "", maxlength: "200", spellcheck: "false", autocomplete: "off", "aria-label": title });
    const note = el("p", { class: "hint", role: "status" }, help || "");
    let answer = null;
    const box = el("dialog", { class: "ask", "aria-label": title },
      el("form", { method: "dialog", onsubmit: () => { answer = input.value; } },
        el("h2", {}, title), input, note,
        el("div", { class: "buttons" },
          el("button", { class: "primary", type: "submit" }, T.proj.ok),
          el("button", { type: "button", onclick: () => box.close() }, T.proj.cancel))));
    box.addEventListener("close", () => { box.remove(); resolve(answer); });
    document.body.append(box);
    box.showModal();
    input.focus();
    input.select();
  });
}

function askYes(title, text, yes) {
  return new Promise((resolve) => {
    let answer = false;
    const box = el("dialog", { class: "ask", "aria-label": title },
      el("h2", {}, title), el("p", {}, text),
      el("div", { class: "buttons" },
        el("button", { class: "primary", type: "button", onclick: () => { answer = true; box.close(); } }, yes),
        el("button", { type: "button", onclick: () => box.close() }, T.proj.cancel)));
    box.addEventListener("close", () => { box.remove(); resolve(answer); });
    document.body.append(box);
    box.showModal();
  });
}

async function newProject(under) {   // → 만든 프로젝트의 경로 또는 null
  for (let value = under ? under + "/" : ""; ;) {
    const name = await askName(under ? T.proj.addUnder(under.split("/").pop()) : T.proj.addTitle, value, T.proj.nameHelp);
    if (name === null || !name.trim()) return null;
    const problem = await changeProjects({ add: name });
    if (!problem) return state.projects.find((p) => p === name.split("/").map((s) => s.trim()).filter(Boolean).join("/")) || null;
    showProjectNote(problem);
    value = name;
  }
}

function projectMenu(path, at) {   // 프로젝트 줄: 「⋯」(그 아래에) 또는 우클릭(누른 자리에)
  const name = path.split("/").pop();
  const count = state.meetings.filter((m) => inside(m.project, path)).length;
  popMenu(at, T.proj.menu(name), [
    [T.proj.addChild, () => newProject(path)],
    [T.proj.rename, async () => {
      const to = await askName(T.proj.renameTitle(name), path, T.proj.nameHelp);
      if (to !== null && to.trim() && to !== path) {
        const problem = await changeProjects({ rename: path, to });
        if (problem) showProjectNote(problem);
      }
    }],
    [T.proj.remove, async () => {
      if (await askYes(T.proj.removeTitle(name), T.proj.removeText(count), T.proj.remove)) {
        const problem = await changeProjects({ remove: path });
        if (problem) showProjectNote(problem);
      }
    }, "danger"],
  ]);
}

function placeSelect(value, onPick, label) {   // 「보관할 곳」: 미분류 / 프로젝트들 / 새 프로젝트…
  const select = el("select", { "aria-label": label || T.proj.place, onchange: async (e) => {
    if (e.target.value !== "\u0000new") return onPick(e.target.value);
    const made = await newProject("");
    if (made) onPick(made);
    else e.target.value = value;
  } },
    el("option", { value: "", selected: !value }, T.proj.unsorted),
    (state.projects || []).map((p) => el("option", { value: p, selected: p === value }, "\u2003".repeat(p.split("/").length - 1) + p.split("/").pop())),
    el("option", { value: "\u0000new" }, T.proj.newOption));
  return select;
}

// --- 회의 하나 ---

function timeNode(t, label) {
  if (state.audio === "none") return el("span", { class: "time", title: T.noRecording }, label || clock(t));
  return el("button", { class: "time", type: "button", title: T.playFrom(clock(t)), onclick: () => playAt(t) }, label || clock(t));
}

function parts(list) {
  return list.map((p) => (p.t === undefined ? p.text : timeNode(p.t)));
}

function renderMinutes(d) {
  if (!d.minutes) return [message(T.noMinutes)];
  const tags = { h1: "h2", h2: "h3", h3: "h4", p: "p" };
  const out = [];
  const lang = trLang(), tr = lang ? trState() : null;
  let list = null;
  d.minutes.forEach((block, i) => {
    const done = tr && tr.blocks.get(i);            // 번역이 온 줄은 그것으로, 아직 차례가 안 온 줄은 원문을 흐리게
    const attrs = tr && !done && i > tr.settled.minutes ? { class: "tr-wait" } : {};
    const body = parts(done ? done.parts : block.parts);
    if (block.kind === "li") {
      if (!list) out.push((list = el("ul", {})));
      list.append(el("li", attrs, body));
    } else {
      list = null;
      out.push(el(tags[block.kind] || "p", attrs, body));
    }
  });
  out.push(el("p", { class: "draft" }, T.draft));
  if (tr) setTimeout(trPump, 0);
  return [madeBy(d), tr && el("div", { id: "tr-bar", class: "tr-bar" }, trBar()), el("article", { class: "minutes" }, out)].filter(Boolean);
}

function madeBy(d) {   // 이 회의록을 쓴 모델. 지금 고른 모델이 다르면 다시 만들 때 무엇으로 쓰는지도 적는다
  if (!d.made) return null;
  const b = state.brain, now = b && b.ready ? modelText(b.label) : "", then = modelText(d.made.model);
  return el("p", { id: "minutes-made", class: "hint minutes-made" }, T.made.by(then, d.made.date), now && now !== then ? " " + T.made.now(now) : "");
}

// --- 그 자리에서 번역해 보기 ---
// 언어를 고르면 처음부터 회의 순서대로 번역해 나간다(서버가 화자가 바뀌는 곳에서 끊어 한 토막씩 답한다).
// 회의록은 번역으로 바꿔 보여 주고, 받아쓰기는 원문 아래에 붙인다. 번역은 서버가 캐시 폴더에 남긴다: 해 둔 언어를 고르면 바로 나온다.
// 언어는 회의마다 고른다(기억해 두면 회의를 열기만 해도 번역이 시작돼 버린다).

function trWhat() {
  return state.tab === "minutes" || state.tab === "transcript" ? state.tab : "";
}

function trStatus(what, lang) {   // {need, done}: 번역할 줄 수와 해 둔 줄 수. 그 탭에 글이 없으면 null
  const t = state.detail && state.detail.translation && state.detail.translation[what];
  return t ? (lang ? t.langs[lang] || null : t) : null;
}

function trLang() {
  if (state.trFor !== state.id) {   // 다른 회의를 열었다: 끄기부터
    state.trFor = state.id;
    state.trLang = "";
    state.tr = null;
  }
  const what = trWhat(), st = what && state.trLang ? trStatus(what, state.trLang) : null;
  return st && st.need > 0 ? state.trLang : "";
}

function trState() {   // 회의와 언어가 바뀌면 새로 시작한다 (전의 요청은 자기 것이 아님을 보고 그만둔다)
  const key = `${state.id}|${state.trLang}`;
  if (!state.tr || state.tr.key !== key) {
    state.tr = { key, lang: state.trLang, blocks: new Map(), lines: new Map(), settled: { minutes: -1, transcript: -1 },
      next: { minutes: 0, transcript: 0 }, paused: { minutes: true, transcript: true }, peeked: { minutes: false, transcript: false },
      busy: false, error: "", model: "", sure: false, since: 0, log: [], logOpen: false };   // 처음에는 멈춰 있다: 해 둔 번역만 보이고, 「번역 시작」을 눌러야 모델에 묻는다
  }
  return state.tr;
}

function trPicker() {
  const what = trWhat(), all = what && trStatus(what);
  if (!all) return null;
  const chosen = trLang();
  const option = (value) => {
    const st = all.langs[value];
    const mark = !st ? "" : st.need === 0 ? T.tr.isSource : st.done >= st.need ? T.tr.isDone : st.done > 0 ? T.tr.isPart : "";
    return el("option", { value, selected: value === chosen, disabled: !!st && st.need === 0 }, T.tr.langs[value] + (mark ? ` (${mark})` : ""));
  };
  return el("label", { class: "tr-pick", title: T.tr.help },
    el("span", {}, T.tr.label),
    el("select", { id: "tr-lang", onchange: (e) => trChoose(e.target.value) }, Object.keys(T.tr.langs).map(option)));
}

function trChoose(lang) {
  state.trFor = state.id;
  state.trLang = lang in T.tr.langs ? lang : "";
  state.tr = null;
  const top = scroller().scrollTop;
  renderMeeting();
  scroller().scrollTop = top;
}

function vendorModels(v, chosen) {   // 고를 수 있는 모델 이름들. 기본 모델이 따로 없는 도구(Codex)는 ""(그 도구의 기본 모델)부터
  return [...new Set([...(v.default ? [] : [""]), ...v.models, ...(chosen === null || chosen === undefined ? [] : [chosen])])];
}

// 회의록과 번역에 쓸 수 있는 외부 AI 모두: 이 PC에 깔린 도구(Claude·Codex)와 API 키로 쓰는 서비스
function outsideModels() {
  const b = state.brain || {};
  return { ...b.vendors, ...b.services };
}

function vendorLabel(v, name) {
  return name ? `${v.name} ${name}` : T.model.vendor.defaultModel(v.name);
}

function modelText(label) {   // 보일 모델 이름. 회사 도구를 기본 모델로 부르면 이름만 오므로(「Codex」) 기본 모델이라고 적는다
  const vendors = Object.values((state.brain && state.brain.vendors) || {});   // API 키로 쓰는 서비스는 늘 모델 이름까지 온다
  return label && vendors.some((v) => v.name === label) ? T.model.vendor.defaultModel(label) : label;
}

function trModelPick() {   // 번역에 쓸 모델: 회의록 모델과 같게 / Ollama의 모델 / 설정에서 연결한 다른 회사의 모델
  const now = state.trModel, tr = state.tr, what = trWhat();
  if (!now) {
    if (!state.trModelAsked) {
      state.trModelAsked = true;
      api("/api/translate").then((got) => { state.trModel = got; trDraw(); }).catch(() => { state.trModelAsked = false; });
    }
    return null;
  }
  const b = state.brain, local = (b && b.ollama && b.ollama.models) || [];
  const option = (provider, model, text, off) => el("option", { value: `${provider}|${model}`, disabled: !!off,
    selected: provider === now.provider && (provider === "same" || model === now.model) }, text);
  const vendor = ([key, v]) => {
    if (!v.found) return [option("", "", T.tr.notFound(v.name), true)];
    if (!v.connected) return [option("", "", T.tr.needConnect, true)];
    return vendorModels(v, now.provider === key ? now.model : null).map((name) => option(key, name, vendorLabel(v, name)));
  };
  const groups = [
    option("same", "", T.tr.same(b && b.ready ? modelText(b.label) : T.model.none)),
    el("optgroup", { label: "Ollama" }, local.length ? local.map((name) => option("ollama", name, name)) : option("", "", T.tr.noLocal, true)),
    // Claude·Codex는 연결하지 않아도 자리를 보이고, API 키로 쓰는 서비스는 연결한 것만 보인다 (넷이나 되어 목록이 길어진다)
    ...Object.entries(outsideModels()).filter(([, v]) => v.connected || v.found !== "key").map((one) => el("optgroup", { label: one[1].name }, vendor(one))),
  ];
  if (now.provider === "ollama" && !local.includes(now.model)) groups.push(option("ollama", now.model, now.model));   // 고른 모델이 지금 목록에 없다
  return el("label", { class: "tr-model" },
    el("span", {}, T.tr.model),
    el("select", { id: "tr-model", disabled: !!(tr && tr.busy && !tr.paused[what]), onchange: (e) => trModelSave(e.target.value) }, groups));
}

async function trModelSave(value) {
  const [provider, model] = value.split("|");
  const got = await post("/api/translate", { provider, model }).catch(() => ({ error: T.failed }));
  const tr = state.tr;
  if (got.error) {
    if (tr) tr.error = got.error;
  } else {
    state.trModel = got;
    if (tr) tr.error = "";
  }
  trDraw();
  trPump();   // 번역하던 중이면 남은 줄은 새로 고른 모델로 이어서 번역한다
}

function trBar() {
  const what = trWhat(), tr = trState(), all = trStatus(what), st = all.langs[tr.lang], name = T.tr.langs[tr.lang];
  const over = tr.next[what] === null, paused = tr.paused[what], fresh = st.done === 0;
  const text = tr.error ? T.tr.failed(tr.error)
    : over ? (st.done >= st.need ? T.tr.done(name, st.done) : T.tr.doneSome(name, st.done, st.need))
    : !paused ? T.tr.busy(name, st.done, st.need) : fresh ? T.tr.ready(name, st.need) : T.tr.paused(name, st.done, st.need);
  const waiting = tr.since && !tr.error && !over ? el("span", { id: "tr-wait", class: "tr-waiting" }, " · " + T.tr.waiting(Math.round((Date.now() - tr.since) / 1000))) : null;
  const log = tr.log.length ? el("details", { class: "tr-log", open: tr.logOpen, ontoggle: (e) => { tr.logOpen = e.target.open; } },
    el("summary", {}, T.tr.log), el("ul", {}, tr.log.slice(-30).map((line) => el("li", {}, line)))) : null;
  const button = (label, onclick, main) => el("button", main ? { class: "primary small", type: "button", onclick } : { class: "link", type: "button", onclick }, label);
  const go = () => { tr.paused[what] = false; tr.error = ""; trDraw(); trPump(); };
  const left = over && !tr.error && st.done < st.need;   // 끝까지 갔는데 남은 줄이 있다: 모델이 번역하지 않고 돌려준 줄
  const rest = () => { tr.next[what] = 0; tr.logOpen = true; go(); };   // 처음부터 다시 훑는다: 해 둔 줄은 묻지 않으므로 남은 줄만 간다
  const again = async () => {   // 그 언어의 번역을 지우고 처음부터 (두 번 눌러야 한다. 지운 뒤에는 「번역 시작」을 기다린다)
    if (!tr.sure) {
      tr.sure = true;
      return trDraw();
    }
    const got = await post(`/api/meetings/${state.id}/translate`, { what, lang: tr.lang, forget: true }).catch(() => null);
    if (got && state.detail && !got.error) state.detail.translation = got;
    trChoose(tr.lang);
  };
  const whole = what === "minutes" && over && !tr.error && st.need > 0 && st.done >= st.need;   // 다 된 회의록만 파일로 저장한다
  const save = async () => {   // 회의록 옆에 <이름>_minutes.<언어>.md로. 손으로 고친 것이 있으면 한 번 더 눌러야 덮어쓴다
    const got = await post(`/api/meetings/${state.id}/translate/save`, { lang: tr.lang, overwrite: !!(tr.saved && tr.saved.exists) }).catch(() => ({ error: T.failed }));
    tr.saved = got;
    trDraw();
  };
  return [
    el("span", { class: "tr-text", role: "status" }, all.main ? T.tr.source(T.tr.langs[all.main]) + " · " : "", text,
      over && tr.model && !(state.trModel && state.trModel.label === tr.model) ? ` · ${modelText(tr.model)}` : "", waiting),   // 번역한 모델이 지금 고른 것과 다를 때만 적는다
    trModelPick(),
    el("span", { class: "tr-do" }, ...[
      !over && !tr.error && (paused ? button(fresh ? T.tr.start : T.tr.resume, go, true) : button(T.tr.stop, () => { tr.paused[what] = true; trDraw(); })),
      tr.error && button(T.tr.retry, go),
      left && button(T.tr.rest, rest, true),
      whole && button(tr.saved && tr.saved.exists ? T.tr.overwrite : T.tr.save, save, true),
      st.done > 0 && !(tr.busy && !paused) && button(tr.sure ? T.tr.againSure : T.tr.again, again),
      button(T.tr.original, () => trChoose("")),
    ].filter(Boolean)),
    left ? el("p", { class: "tr-why" }, T.tr.leftWhy) : null,
    whole && tr.saved ? el("p", { id: "tr-saved", class: "tr-why", role: "status" }, tr.saved.error || T.tr.saved(tr.saved.name),
      !tr.saved.error && [" ", button(T.files.open, () => openFolder(state.id))]) : null,
    log,
  ].filter(Boolean);
}

function trDraw() {
  if ($("tr-bar") && state.tr && trLang()) $("tr-bar").replaceChildren(...trBar());
  const pick = $("tr-lang") && $("tr-lang").closest(".tr-pick"), fresh = pick && trPicker();   // 선택 칸의 상태(번역 완료 등)도 따라간다
  if (fresh && document.activeElement !== $("tr-lang")) pick.replaceWith(fresh);
}

function trPut(i, text) {   // 받아쓰기의 i번째 발언 아래에 번역을 붙인다
  const body = state.paragraphs[i] && state.paragraphs[i].querySelector(".line-body");
  if (!body || body.querySelector(".tr")) return;
  body.querySelector("p").after(el("p", { class: "tr", lang: state.trLang }, text));
}

async function trPump() {   // 지금 보는 탭: 먼저 해 둔 번역을 받아 보이고(모델에 묻지 않는다), 「번역 시작」 뒤에는 순서대로 끝나거나 멈출 때까지
  const tr = state.tr;
  if (!tr || tr.busy || tr.error || !trLang()) return;
  tr.busy = true;
  const id = state.id;
  try {
    for (;;) {
      const what = tr === state.tr && id === state.id && trLang() ? trWhat() : "";
      if (!what) break;
      const peek = !tr.peeked[what];
      if (!peek && (tr.paused[what] || tr.next[what] === null)) break;
      const began = Date.now();
      tr.since = peek ? 0 : began;   // 모델의 답을 기다리는 동안 흐르는 시간을 보인다 (해 둔 것만 볼 때는 아니다)
      trDraw();
      const tick = peek ? 0 : setInterval(() => { if ($("tr-wait")) $("tr-wait").textContent = " · " + T.tr.waiting(Math.round((Date.now() - began) / 1000)); }, 1000);
      const answer = await post(`/api/meetings/${id}/translate`, { what, lang: tr.lang, start: peek ? 0 : tr.next[what], kept: peek }).catch(() => ({ error: T.failed }));
      clearInterval(tick);
      tr.since = 0;
      const at = new Date().toLocaleTimeString(T.locale), took = Math.round((Date.now() - began) / 1000);
      if (tr !== state.tr) return;   // 그사이 회의나 언어가 바뀌었다
      if (answer.error) {
        tr.error = answer.error;
        if (!peek) tr.log.push(T.tr.logFailed(at, answer.error.split("\n")[0]));
        break;
      }
      if (!peek) tr.log.push(T.tr.logGot(at, modelText(answer.model || ""), answer.got || 0, answer.asked || 0, took));
      tr.peeked[what] = true;
      if (answer.model) tr.model = answer.model;
      tr.settled[what] = answer.end;
      tr.next[what] = answer.next;
      const st = trStatus(what, tr.lang);
      if (st) Object.assign(st, { need: answer.need, done: answer.done });
      for (const item of answer.items) {
        if (what === "minutes") tr.blocks.set(item.i, item);
        else tr.lines.set(item.i, item.text);
      }
      if (state.tab !== what || !state.detail || state.detail.id !== id) continue;
      if (what === "transcript") answer.items.forEach((item) => trPut(item.i, item.text));
      else {   // 온 만큼 다시 그린다 (읽던 자리는 그대로)
        const top = scroller().scrollTop;
        $("panel").replaceChildren(...renderMinutes(state.detail));
        scroller().scrollTop = top;
      }
    }
  } finally {
    tr.busy = false;
    if (tr === state.tr) trDraw();
  }
}

function speakerName(d, label) {
  const s = d.speakers.find((x) => x.label === label);
  if (s && s.name) return { text: s.name, guessed: false };
  if (s && s.guess) return { text: `${s.guess.name}?`, guessed: true };
  return { text: T.speaker(label), guessed: false };
}

function renderTranscript(d) {
  if (!d.transcript.length) return [message(T.noTranscript)];
  state.paragraphs = d.transcript.map((line) => {
    const who = line.speaker && speakerName(d, line.speaker);
    return el("div", { class: "line" },
      timeNode(line.t),
      el("div", { class: "line-body" },
        who && el("span", { class: "who" + (who.guessed ? " guessed" : ""), title: who.guessed ? T.guessed : null }, who.text),
        el("p", {}, line.text),
        line.flag && el("p", { class: "flag" }, "※ ", timeNode(line.flag.t), " ", T.flag("", speakerName(d, line.flag.speaker).text).trim())));
  });
  const tr = trLang() ? trState() : null;
  if (tr) {
    tr.lines.forEach((text, i) => trPut(i, text));
    setTimeout(trPump, 0);
  }
  return [tr && el("div", { id: "tr-bar", class: "tr-bar" }, trBar()),
    el("article", { class: "transcript" }, state.paragraphs, el("p", { class: "draft" }, T.draft))].filter(Boolean);
}

// 처음 화면: 회의를 고르지 않았을 때. 할 수 있는 일 둘과 지금 상태를 보여 준다.
function renderHome() {
  const o = state.options, b = state.brain, can = o.recording && o.recording.available;
  const go = (hash) => () => { location.hash = hash; };
  const card = (text, ...buttons) => el("section", { class: "card" }, el("div", { class: "card-head" }, el("strong", {}, text[0])),
    el("p", { class: "hint" }, text[1]), el("div", { class: "buttons" }, buttons));
  $("head").replaceChildren();
  hidePlayer();
  $("panel").replaceChildren(el("article", { class: "home" },
    el("h1", {}, T.home.title),
    el("div", { class: "home-cards" },
      card(can ? T.home.record : [T.home.record[0], T.rec.unavailable],
        can && el("button", { class: "primary", type: "button", onclick: go("#/record/audio") }, T.rec.audio),
        can && el("button", { type: "button", onclick: go("#/record/video") }, T.rec.video)),
      card(o.picker ? T.home.bringInPlace : T.home.bring, el("button", { type: "button", onclick: openImport }, T.home.pick), o.picker && moveCheck())),
    el("section", { class: "home-status" }, el("h2", { class: "side-label" }, T.home.status),
      el("p", {}, b ? T.home.model(b.ready ? modelText(b.label) : null) : T.home.modelWait, " ", el("a", { href: "#/settings" }, T.model.setup)),
      el("p", {}, T.home.terms(o.masters.length), " ", el("a", { href: "#/terms" }, o.masters.length ? T.terms.link : T.terms.makeLink)),
      can && el("p", {}, el("a", { href: "#/setup" }, T.setup.link))),
    el("p", { class: "soft" }, state.meetings.length ? T.home.list : T.noMeetingsHelp)));
}

function renderHead() {
  const d = state.detail;
  const named = d.speakers.filter((s) => s.label !== "?").length;
  const dated = when(d.started) && `${T.dated[d.dated_by] || T.dated.file} ${when(d.started)}`;
  const meta = [dated, runTime(d) !== null && T.duration(runTime(d)), named > 0 && T.speakerCount(named)].filter(Boolean);
  const tabs = Object.keys(T.tabs).map((tab) =>
    el("a", { class: "tab" + (tab === state.tab ? " on" : ""), href: `#/m/${d.id}/${tab}`, role: "tab", "aria-selected": String(tab === state.tab) },
      T.tabs[tab], d.todo[tab] > 0 && el("span", { class: "badge todo count" }, String(d.todo[tab]))));
  const rename = () => {
    state.renaming = true;
    renderHead();
    $("title-input").focus();
    $("title-input").select();
  };
  const title = state.renaming
    ? el("form", { class: "title-edit", onsubmit: (e) => { e.preventDefault(); saveTitle(); } },
        el("input", { type: "text", id: "title-input", value: d.title || "", maxlength: "80", placeholder: T.title.placeholder, "aria-label": T.title.label,
          spellcheck: "false", autocomplete: "off", onkeydown: (e) => e.key === "Escape" && renameDone() }),
        el("button", { class: "primary", type: "submit" }, T.title.save),
        el("button", { type: "button", onclick: renameDone }, T.title.cancel),
        el("span", { id: "title-note", class: "hint", role: "status" }))
    : el("div", { class: "title-row" }, el("h1", {}, d.title || T.untitled),
        el("button", { class: "link", type: "button", onclick: rename }, T.title.rename));
  $("head").replaceChildren(...[
    title,
    el("p", { class: "meta" }, meta.join(" · ")),
    el("div", { class: "place-row" }, el("span", { class: "hint" }, T.proj.place),
      placeSelect(d.project || "", (p) => placeMeeting(d.id, { project: p })), pinButton(d, true),
      el("button", { class: "link", type: "button", id: "open-folder", title: T.files.help, onclick: () => openFolder(d.id) }, T.files.open)),
    lastRun(d.last_run),   // 돌린 적이 없으면 null: replaceChildren은 null을 글자 "null"로 넣으므로 걸러 낸다
    el("div", { id: "actions" }),
    el("div", { class: "tabs-row" }, el("nav", { class: "tabs", role: "tablist" }, tabs), trPicker())].filter(Boolean));
  state.shown = "";
  renderActions();
}

function eraseMeeting(d) {   // 회의 지우기: 결과(고르면 원본도)를 휴지통으로. 실패하면 창에 까닭을 두고 닫지 않는다
  const name = d.title || T.untitled;
  const media = d.media_name && el("input", { type: "checkbox", id: "erase-media" });
  const note = el("p", { class: "hint" });
  const problem = el("p", { class: "erase-problem", role: "alert" });
  const yes = el("button", { class: "primary danger", type: "button" }, T.erase.yes);
  const tell = () => { note.textContent = media && !media.checked ? T.erase.keepNote : T.erase.trashNote; };
  const box = el("dialog", { class: "ask", "aria-label": T.erase.title(name) },
    el("h2", {}, T.erase.title(name)), el("p", {}, T.erase.results),
    media && el("label", { class: "erase-media" }, media, el("span", {}, T.erase.media), el("span", { class: "hint" }, d.media_name)),
    note, problem,
    el("div", { class: "buttons" }, yes, el("button", { type: "button", onclick: () => box.close() }, T.proj.cancel)));
  if (media) media.addEventListener("change", tell);
  tell();
  yes.addEventListener("click", async () => {
    yes.disabled = true;
    problem.textContent = "";
    const done = await post(`/api/meetings/${d.id}/delete`, { media: !!(media && media.checked) }).catch(() => ({ error: T.failed }));
    yes.disabled = false;
    if (done.error) return void (problem.textContent = done.error);
    box.close();
    if (state.id === d.id) {   // 보던 회의를 지웠으면 처음 화면으로
      state.detail = null;
      location.hash = "#/";
    }
    await refresh();
  });
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
}

function renameDone() {
  state.renaming = false;
  renderHead();
}

async function saveTitle() {   // 제목은 회의의 정보 파일에 적는다. 파일 이름은 그대로다
  const done = await post(`/api/meetings/${state.id}/title`, { title: $("title-input").value }).catch(() => ({ error: T.failed }));
  if (done.error) return void ($("title-note").textContent = done.error);
  state.detail.title = done.title;
  const listed = state.meetings.find((m) => m.id === done.id);
  if (listed) listed.title = done.title;
  renderList();
  renameDone();
}

function renderMeeting() {
  const d = state.detail;
  if (!d) return renderHome();
  renderHead();
  state.paragraphs = [];
  const draw = { transcript: renderTranscript, speakers: renderSpeakers, proposals: renderProposals }[state.tab] || renderMinutes;
  $("panel").replaceChildren(...draw(d));
  $("player").hidden = state.audio === "none";
  note();
  showScreen(state.wantScreen);
  toTop();
}

// --- 사람이 정할 것: 화자 이름, 용어 제안 ---

async function reload(tab, said) {
  const id = state.id;
  const [fresh, options] = await Promise.all([api(`/api/meetings/${id}`).catch(() => null), api("/api/options").catch(() => null)]);
  if (options) state.options = options;
  if (!fresh || id !== state.id) return;
  state.detail = fresh;
  state.said = { [tab]: said };
  renderMeeting();
  refresh();
}

function said(tab) {
  const text = state.said[tab];
  return el("div", { id: `${tab}-note`, class: "settings-note", role: "status" },
    Array.isArray(text) ? text.map((line) => el("div", {}, line)) : text || "");
}

function renderSpeakers(d) {
  const list = d.speakers.filter((s) => s.label !== "?");
  if (!list.length) return [message(T.people.none, T.people.noneHelp)];
  const can = state.audio !== "none";
  const cards = list.map((s) => el("div", { class: "card person" },
    el("div", { class: "card-head" },
      el("strong", {}, T.speaker(s.label)),
      el("span", { class: "soft" }, T.people.spoke(clock(s.seconds))),
      el("span", { class: "badge" + (s.name ? " stage-minutes" : s.guess ? " todo" : "") },
        s.name ? T.people.confirmed : s.guess ? T.people.guess(s.guess.score.toFixed(2)) : T.people.unnamed)),
    el("input", { type: "text", id: `name-${s.label}`, list: "people", value: s.name || (s.guess ? s.guess.name : ""), maxlength: "60",
      placeholder: T.people.placeholder, "aria-label": T.people.name(s.label), autocomplete: "off", spellcheck: "false",
      onkeydown: (e) => e.key === "Enter" && saveNames() }),
    s.guess && el("p", { class: "hint" }, T.people.guessHelp),
    s.samples.length
      ? el("ul", { class: "samples" }, s.samples.map((x) => el("li", {},
          can ? el("button", { class: "time", type: "button", title: T.people.sample(clock(x.t)), onclick: () => playAt(x.t, x.end) }, `▶ ${clock(x.t)}`)
              : el("span", { class: "time", title: T.noRecording }, clock(x.t)),
          el("span", {}, x.text))))
      : el("p", { class: "hint" }, T.people.noSamples)));
  return [el("article", { class: "people" },
    el("p", { class: "hint" }, T.people.intro),
    el("datalist", { id: "people" }, state.options.people.map((name) => el("option", { value: name }))),
    cards,
    el("div", { class: "buttons" }, el("button", { class: "primary", type: "button", onclick: saveNames }, T.people.save)),
    said("speakers"))];
}

async function saveNames() {
  const names = {};
  for (const s of state.detail.speakers.filter((x) => x.label !== "?")) {
    const typed = $(`name-${s.label}`).value.trim();
    if (typed === (s.name || "") && !(typed === "" && s.guess)) continue;   // 그대로다 (추정을 비운 것은 추정을 지우라는 뜻)
    names[s.label] = typed;
  }
  if (!Object.keys(names).length) return void ($("speakers-note").textContent = T.people.nothing);
  const done = await post(`/api/meetings/${state.id}/speakers`, { names }).catch(() => ({ error: T.failed }));
  if (done.error) return void ($("speakers-note").textContent = done.error);
  const named = Object.keys(done.named).length > 0;
  await reload("speakers", [T.people.saved,
    done.learned.length ? T.people.learned(done.learned.join(", ")) : named && !done.voices ? T.people.noVoices : "",
    done.minutes === "redrawn" ? T.people.redrawn : done.minutes === "old" ? T.people.old : "", done.message].filter(Boolean));
}

function renderProposals(d) {
  const p = d.proposals;
  const note = said("proposals");
  if (!p) return [message(T.prop.none, T.prop.noneHelp)];
  if (!p.items.length) return [el("article", {}, message(T.prop.empty), note, state.said.problems && problemList(state.said.problems))];
  const o = state.options;
  const master = [p.terms, d.info && d.info.terms, o.defaults.terms, o.masters[0]].find(Boolean) || "";
  const pick = (id, value, label, checked) => el("label", { class: "pick" },
    el("input", { type: "radio", name: `prop-${id}`, value, checked }), el("span", {}, label));
  const cards = p.items.map((item) => el("div", { class: "card prop", "data-id": item.id, "data-canonical": item.canonical },
    el("div", { class: "card-head" },
      el("input", { type: "text", class: "canonical", value: item.canonical, "aria-label": T.prop.canonical, maxlength: "80", spellcheck: "false" }),
      item.alias ? el("span", { class: "soft" }, "← ", T.prop.wrote(item.alias)) : el("span", { class: "badge" }, T.prop.isNew)),
    el("p", { class: "hint" }, item.seen ? T.prop.seen(item.seen.count, timeNode(item.seen.t), item.seen.example) : parts(item.note)),
    el("div", { class: "picks", role: "radiogroup", "aria-label": item.canonical },
      pick(item.id, "accept", T.prop.accept, false), pick(item.id, "reject", T.prop.reject, item.rejected), pick(item.id, "later", T.prop.later, !item.rejected))));
  const all = () => document.querySelectorAll(".prop input[value=accept]").forEach((radio) => { radio.checked = true; });
  return [el("article", { class: "proposals" },
    el("p", { class: "hint" }, T.prop.intro),
    el("label", { class: "field wide" }, el("span", {}, T.prop.master),
      el("input", { type: "text", id: "prop-master", list: "masters", value: master, maxlength: "60", autocomplete: "off", spellcheck: "false" })),
    el("datalist", { id: "masters" }, o.masters.map((name) => el("option", { value: name }))),
    cards,
    el("div", { class: "buttons" },
      el("button", { class: "primary", type: "button", onclick: decideProposals }, T.prop.apply),
      el("button", { type: "button", onclick: all }, T.prop.all)),
    note, state.said.problems && problemList(state.said.problems))];
}

function problemList(problems) {
  return el("div", { class: "notice bad" }, el("p", {}, T.prop.problems), el("ul", {}, problems.map((line) => el("li", {}, line))),
    el("p", {}, el("a", { href: "#/terms" }, T.prop.edit)));
}

async function decideProposals() {
  const accept = [], reject = [];
  for (const card of document.querySelectorAll(".prop")) {
    const picked = card.querySelector("input[type=radio]:checked").value, id = card.dataset.id;
    const typed = card.querySelector(".canonical").value.trim();
    if (picked === "accept") accept.push(typed === card.dataset.canonical ? { id } : { id, canonical: typed });
    else if (picked === "reject") reject.push(id);
  }
  const say = (text) => void ($("proposals-note").textContent = text);
  const terms = $("prop-master").value.trim();
  if (!accept.length && !reject.length) return say(T.prop.nothing);
  if (!terms) return say(T.prop.needMaster);
  const done = await post(`/api/meetings/${state.id}/proposals`, { terms, accept, reject }).catch(() => ({ error: T.failed }));
  if (done.error) return say(done.error);
  await reload("proposals", [T.prop.done(done, terms), done.message].filter(Boolean));
  if (done.problems.length) {
    state.said.problems = done.problems;
    renderMeeting();
  }
}

// --- 용어 마스터 ---

function keepDraft() {
  // 저장하지 않고 다른 화면으로 가도 쓰던 글을 잃지 않게 들고 있는다 (묻는 창을 띄우지 않는다)
  const t = state.terms;
  if (state.view !== "terms" || !t || t.error || !$("terms-edit")) return;
  const text = termsNow();
  if (text !== t.text) state.kept = { name: t.name, text };
}

// 용어 마스터의 글(한 줄에 용어 하나: 정식 표기 = 표기, 표기   # 설명)을 표의 줄로 읽고, 다시 글로 적는다. 읽는 규칙은 scribe/terms.py와 같다.
function termRows(text) {
  const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/);
  if (lines[lines.length - 1] === "") lines.pop();
  return lines.map((raw) => {
    const hit = /(?:^|\s)#/.exec(raw);
    const body = (hit ? raw.slice(0, hit.index) : raw).trim(), note = hit ? raw.slice(hit.index + hit[0].length).trim() : "";
    const at = body.indexOf("=");
    const canonical = (at < 0 ? body : body.slice(0, at)).trim();
    if (!canonical) return { raw, memo: hit && !body ? note : null };   // 용어가 아닌 줄: 메모(# …)는 보이고, 빈 줄은 자리만 지킨다
    return { canonical, aliases: at < 0 ? "" : aliasList(body.slice(at + 1)), note };
  });
}

function aliasList(text) {
  return text.split(/[,、]/).map((a) => a.trim()).filter(Boolean).join(", ");
}

function termText(rows) {
  const lines = rows.map((r) => {
    if (r.canonical === undefined) return r.memo === null ? r.raw : `# ${r.memo.trim()}`.trim();
    const canonical = r.canonical.trim(), aliases = aliasList(r.aliases), note = r.note.trim();
    return canonical ? canonical + (aliases ? ` = ${aliases}` : "") + (note ? `   # ${note}` : "") : null;   // 정식 표기가 빈 줄은 적지 않는다
  }).filter((line) => line !== null);
  return lines.length ? lines.join("\n") + "\n" : "";
}

function termsNow() {   // 지금 화면에 있는 용어 목록의 글
  const t = state.terms;
  if (t.mode === "text") return $("terms-text") ? $("terms-text").value : (t.draft === undefined ? t.text : t.draft);
  return t.dirty && t.rows ? termText(t.rows) : (t.draft === undefined ? t.text : t.draft);
}

function termsMode(mode) {   // 표 ↔ 글. 고치던 것은 들고 간다
  const t = state.terms, text = termsNow();
  Object.assign(t, { mode, rows: null, dirty: false, draft: text === t.text ? undefined : text });
  renderTerms();
}

function termTable(t) {
  if (!t.rows) t.rows = termRows(t.draft === undefined ? t.text : t.draft);
  const rows = t.rows, shown = rows.filter((r) => r.canonical !== undefined || r.memo !== null);
  const change = (fn, focus) => () => {
    fn();
    t.dirty = true;
    renderTerms();
    if (focus) focus();
  };
  const move = (r, by) => change(() => {   // 보이는 줄끼리 자리를 바꾼다
    const to = shown[shown.indexOf(r) + by], a = rows.indexOf(r), b = rows.indexOf(to);
    [rows[a], rows[b]] = [rows[b], rows[a]];
  });
  const input = (r, key, label, extra) => el("input", { type: "text", value: r[key], "aria-label": label, placeholder: label, spellcheck: "false", autocomplete: "off",
    ...extra, oninput: (e) => { r[key] = e.target.value; t.dirty = true; } });
  const tools = (r, i) => el("div", { class: "term-tools" },
    el("button", { type: "button", class: "icon", title: T.terms.up, "aria-label": T.terms.up, disabled: i === 0, onclick: move(r, -1) }, "↑"),
    el("button", { type: "button", class: "icon", title: T.terms.down, "aria-label": T.terms.down, disabled: i === shown.length - 1, onclick: move(r, 1) }, "↓"),
    el("button", { type: "button", class: "icon", title: T.terms.remove, "aria-label": T.terms.remove, onclick: change(() => rows.splice(rows.indexOf(r), 1)) }, "✕"));
  const add = (row, cls) => change(() => rows.push(row), () => {
    const made = document.querySelectorAll(`#terms-edit .${cls}`);
    if (made.length) made[made.length - 1].focus();
  });
  return el("div", { id: "terms-edit", class: "term-table" },
    shown.length > 0 && el("div", { class: "term-row term-head", "aria-hidden": "true" },
      el("span", {}, T.terms.canonical), el("span", {}, T.terms.aliases), el("span", {}, T.terms.note), el("span", {})),
    shown.map((r, i) => r.canonical === undefined
      ? el("div", { class: "term-row memo" }, input(r, "memo", T.terms.memo, { class: "term-memo" }), tools(r, i))
      : el("div", { class: "term-row" }, input(r, "canonical", T.terms.canonical, { class: "term-canonical" }),
          input(r, "aliases", T.terms.aliases), input(r, "note", T.terms.note), tools(r, i))),
    shown.length === 0 && el("p", { class: "soft" }, T.terms.empty),
    el("div", { class: "buttons" },
      el("button", { type: "button", onclick: add({ canonical: "", aliases: "", note: "" }, "term-canonical") }, T.terms.add),
      el("button", { type: "button", class: "link", onclick: add({ raw: "", memo: "" }, "term-memo") }, T.terms.addMemo)));
}

function renderTerms() {
  const t = state.terms, o = state.options;
  hidePlayer();
  $("head").replaceChildren(back(), el("h1", {}, T.terms.title), el("p", { class: "meta" }, T.terms.intro));
  const go = (name) => { location.hash = name ? `#/terms/${encodeURIComponent(name)}` : "#/terms/"; };   // #/terms/ = 새로 만들기
  const fresh = !t || Boolean(t.error);   // 새 이름을 적는 중
  const names = !fresh && !o.masters.includes(t.name) ? [...o.masters, t.name] : o.masters;
  const chooser = el("div", { class: "fields" },
    names.length > 0 && el("label", { class: "field" }, el("span", {}, T.terms.pick),
      el("select", { id: "terms-pick", onchange: (e) => go(e.target.value) },
        names.map((name) => el("option", { value: name, selected: !fresh && name === t.name }, name)),
        el("option", { value: "", selected: fresh }, T.terms.newOne))),
    fresh && el("label", { class: "field" }, el("span", {}, T.terms.newName),
      el("input", { type: "text", id: "terms-new", maxlength: "60", autocomplete: "off", spellcheck: "false", placeholder: T.terms.namePlaceholder,
        onkeydown: (e) => e.key === "Enter" && go($("terms-new").value.trim()) })),
    fresh && el("button", { class: "primary", type: "button", onclick: () => go($("terms-new").value.trim()) }, T.terms.make));
  // 새로 만들 때: 무엇에 쓰는 목록인지부터 알려 준다
  const about = fresh && el("section", { class: "card" },
    names.length === 0 && el("div", { class: "card-head" }, el("strong", {}, T.terms.none)),
    el("ul", { class: "about" }, T.terms.about.map((line) => el("li", {}, line))));
  const body = [about, chooser];
  if (t && t.error) body.push(el("p", { class: "notice bad" }, t.error));
  else if (t) {
    const asText = t.mode === "text";
    const area = asText && el("textarea", { id: "terms-text", rows: "18", spellcheck: "false", "aria-label": T.terms.text });
    if (area) area.value = t.draft === undefined ? t.text : t.draft;
    body.push(
      !t.exists && el("p", { class: "hint" }, T.terms.isNew),
      asText ? el("div", { id: "terms-edit" }, area, el("p", { class: "hint" }, T.terms.format)) : termTable(t),
      el("div", { class: "buttons" },
        el("button", { class: "primary", type: "button", onclick: () => saveTerms(false) }, T.terms.save),
        t.exists && el("button", { type: "button", onclick: checkTerms }, T.terms.check),
        el("button", { type: "button", class: "link", onclick: () => termsMode(asText ? "table" : "text") }, asText ? T.terms.asTable : T.terms.asText)),
      el("div", { id: "terms-note", class: "settings-note", role: "status" }, t.note || ""),
      t.problems && el("div", { class: "notice bad" }, el("p", {}, T.terms.notSaved), el("ul", {}, t.problems.map((line) => el("li", {}, line))),
        el("div", { class: "buttons" }, el("button", { type: "button", onclick: () => saveTerms(true) }, T.terms.anyway))),
      t.report && el("div", { class: "notice" }, el("pre", {}, t.report)));
  }
  $("panel").replaceChildren(el("article", { class: "settings terms" }, body));
}

async function saveTerms(anyway) {
  const t = state.terms, text = termsNow();
  const done = await post("/api/terms", { name: t.name, text, anyway }).catch(() => ({ error: T.failed }));
  Object.assign(t, { draft: text, problems: null, report: null, note: done.error || "" });
  if (!done.error && done.saved) {
    Object.assign(t, { text: text.endsWith("\n") || !text ? text : text + "\n", draft: undefined, rows: null, dirty: false, exists: true, note: T.terms.saved(done) });
    state.kept = null;
    state.options = await api("/api/options").catch(() => state.options);
  } else if (!done.error) t.problems = done.problems;
  renderTerms();
}

async function checkTerms() {
  $("terms-note").textContent = T.terms.checking;
  const t = state.terms, draft = termsNow();
  const done = await post("/api/terms/check", { name: t.name }).catch(() => ({ error: T.failed }));
  Object.assign(t, { draft: draft === t.text ? undefined : draft, report: done.report || null, note: done.error || "" });
  renderTerms();
}

// --- 일 시키기 ---

function choice(id, label, options, picked) {
  return el("label", { class: "field" }, el("span", {}, label),
    el("select", { id }, options.map(([value, text]) => el("option", { value, selected: value === picked }, text))));
}

function termChoice(d) {
  const o = state.options;
  const picked = (d.info && d.info.terms) || o.defaults.terms || "";
  return choice("opt-terms", T.run.terms, [["", T.run.noTerms], ...o.masters.map((name) => [name, name])], o.masters.includes(picked) ? picked : "");
}

function againForm(d) {
  const b = state.brain;
  const models = b && b.provider === "ollama" ? b.ollama.models : [];
  return [el("details", { class: "again" },
    el("summary", {}, T.again.open),
    el("div", { class: "buttons" },
      state.options.masters.length > 0 && termChoice(d),
      models.length > 1 && choice("opt-model", T.again.model, [["", T.again.sameModel], ...models.map((name) => [name, name])], ""),
      el("button", { type: "button", onclick: () => run("minutes") }, T.again.go)),
    el("p", { class: "hint" }, T.again.kept))];
}

function runForm(d) {
  const o = state.options;
  if (d.stage === "minutes") return againForm(d);
  const noModel = !!state.brain && !state.brain.ready;   // 회의록을 쓸 모델이 없다: 끝까지 할 수 없는 단추를 앞세우지 않는다
  const model = noModel ? [el("p", { class: "hint" }, T.run.noModel, " ", el("a", { href: "#/settings" }, T.model.setup))] : [];
  if (d.stage === "recorded" || (d.stage === "transcribed" && d.has_media)) {   // transcribed: 화자 구분에서 그만뒀거나 실패했다. 처음부터 다시 할 수 있게 한다
    if (!d.has_media) return [el("p", { class: "hint" }, T.run.needRecording)];
    return [
      el("div", { class: "fields" },
        termChoice(d),
        choice("opt-lang", T.run.lang, [["", T.run.autoLang], ...Object.entries(T.run.langs)], (d.info && d.info.lang) || ""),
        el("label", { class: "field" }, el("span", {}, T.run.speakers),
          el("input", { id: "opt-speakers", type: "number", min: "1", max: "30", placeholder: T.run.speakersHint })),
        !o.masters.length && el("a", { class: "hint", href: "#/terms" }, T.terms.makeLink)),
      el("div", { class: "buttons" },
        d.stage === "transcribed" && el("button", { class: noModel ? "" : "primary", type: "button", onclick: () => run("minutes") }, T.run.minutes),
        noModel && el("button", { class: "primary", type: "button", onclick: () => run("transcribe") }, T.run.transcribe),
        el("button", { class: noModel || d.stage === "transcribed" ? "" : "primary", type: "button", onclick: () => run("all") }, T.run.all),
        !noModel && el("button", { type: "button", onclick: () => run("transcribe") }, T.run.transcribe),
        el("span", { class: "hint" }, { library: T.run.intoLibrary, recording: T.run.intoRecording, folder: T.run.intoFolder }[d.results] || T.run.besideRecording)),
      ...model,
    ];
  }
  return [
    el("div", { class: "buttons" },
      o.masters.length > 0 && termChoice(d),
      el("button", { class: "primary", type: "button", onclick: () => run("minutes") }, T.run.minutes)),
    ...model,
  ];
}

function renderActions() {
  const d = state.detail, box = $("actions");
  if (!d || !box) return;
  const job = d.job;
  const key = JSON.stringify([d.stage, d.has_media, state.brain && state.brain.ready, state.refused, job && [job.id, job.state, job.stage, job.done, job.total]]);
  if (key === state.shown) return;
  state.shown = key;
  if (activeJob(d)) {
    const p = percent(job);
    const label = job.state === "queued" ? T.job.queued : T.job.stage[job.stage] || T.job.starting;
    box.replaceChildren(el("div", { class: "working-row" },
      el("progress", p === null ? {} : { max: "100", value: String(p) }),
      el("span", { class: "working-text", role: "status" }, p === null ? label : `${label} ${p}%`,
        job.started && el("span", { class: "working-since" }, T.job.since(wallClock(job.started)))),
      el("button", { type: "button", onclick: () => cancel(job.id) }, T.run.cancel)));
    return;
  }
  const notes = [];
  if (state.refused) notes.push(el("div", { class: "notice bad", role: "alert" }, el("p", {}, state.refused)));
  else if (job && job.state === "failed") {
    notes.push(el("div", { class: "notice bad", role: "alert" }, el("p", {}, T.job.failed), el("pre", {}, job.tail.slice(-8).join("\n"))));
  } else if (job && job.state === "cancelled") notes.push(el("div", { class: "notice" }, el("p", {}, T.job.cancelled)));
  if (job && job.message) notes.push(el("div", { class: "notice", role: "status" }, job.message.split("\n").map((line) => el("p", {}, line))));   // 따로 남긴 파일 등
  box.replaceChildren(...notes, ...runForm(d));
}

async function run(steps) {
  const body = { steps };
  const pick = (id) => ($(id) ? $(id).value : "");
  if (pick("opt-terms")) body.terms = pick("opt-terms");
  if (pick("opt-lang")) body.lang = pick("opt-lang");
  if (pick("opt-speakers")) body.speakers = Number(pick("opt-speakers"));
  if (steps === "minutes" && pick("opt-model")) body.model = pick("opt-model");
  const answer = await post(`/api/meetings/${state.id}/run`, body).catch(() => ({ error: T.failed }));
  state.refused = answer.error || "";
  await refresh();
}

async function cancel(jobId) {
  await post(`/api/jobs/${jobId}/cancel`).catch(() => null);
  await refresh();
}

// 목록을 다시 읽는다. 일이 돌 때는 자주, 아니면 가끔(터미널에서 녹화한 회의가 나타나게).
async function refresh() {
  let list;
  try {
    list = await api("/api/meetings");
  } catch (e) {
    if (e.message !== "locked") {   // 앱이 꺼졌거나 잠깐 닿지 않는다: 알리고, 다시 닿으면 스스로 이어 간다
      offline(true);
      schedule();
    }
    return;
  }
  offline(false);
  await loadProjects();
  const was = state.meetings.length;
  state.meetings = list;
  renderList();
  if (state.view === "meeting" && !state.detail && !state.id && !was !== !list.length) renderMeeting();   // 첫 회의가 생겼다(또는 다 사라졌다): 빈 화면의 안내를 맞춘다
  const d = state.detail, now = d && list.find((m) => m.id === d.id);
  if (d && now) {
    const finished = activeJob(d) && !activeJob(now);
    if (finished || now.stage !== d.stage || now.has_media !== d.has_media) {
      const fresh = await api(`/api/meetings/${d.id}`).catch(() => null);
      if (fresh && state.id === fresh.id) {
        state.detail = fresh;
        if (state.audio === "none" || fresh.audio === "none") state.audio = fresh.audio;
        if (finished && fresh.minutes && state.tab === "transcript" && !d.transcript.length) state.tab = "minutes";
        renderMeeting();
      }
    } else {
      d.job = now.job;
      renderActions();
    }
  }
  schedule();
}

function schedule() {
  clearTimeout(state.timer);
  const busy = state.meetings.some(activeJob);
  state.timer = setTimeout(() => (document.hidden && !busy ? schedule() : refresh()), busy ? 1000 : 5000);
}

// --- 파일 가져오기 ---

function bringNote(text) {
  if ($("import-note")) $("import-note").textContent = text || "";
  tellBar(text, "import");
}

function upload(file) {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/import?name=${encodeURIComponent(file.name)}`);
    xhr.upload.onprogress = (e) => e.lengthComputable && bringNote(T.bring.copying(file.name, Math.floor((100 * e.loaded) / e.total)));
    xhr.onload = () => {
      let answer = {};
      try {
        answer = JSON.parse(xhr.responseText);
      } catch (e) { /* 글로 온 답 */ }
      resolve(xhr.status === 201 ? answer : { error: answer.error || T.bring.failed(file.name) });
    };
    xhr.onerror = () => resolve({ error: T.bring.failed(file.name) });
    xhr.send(file);
  });
}

async function bring(files) {
  let last = null, problem = "";
  const got = [];
  for (const file of files) {
    bringNote(T.bring.copying(file.name, 0));
    const answer = await upload(file);
    if (answer.error) problem = answer.error;
    else {
      last = answer.id || last;
      got.push(answer);
    }
  }
  bringNote(problem || broughtNote(got, T.bring.done));   // 끌어다 놓은 파일은 옮기지 않고 복사한다
  await placeBrought(got.map((p) => p.id));
  await refresh();
  if (last) goTelling(`#/m/${last}`, problem, "import");
}

async function placeBrought(ids) {   // 가져온 회의를 「보관할 곳」에 둔다
  const place = lastPlace();
  for (const id of place ? ids.filter(Boolean) : []) await post(`/api/meetings/${id}/place`, { project: place }).catch(() => null);
}

// 「녹화 폴더로 옮기기」. 다른 드라이브에서 오는 큰 파일은 오래 걸리므로 그동안 어디까지 왔는지 묻는다
async function bringHere(url, data) {
  const move = !!state.moveIn;
  let done = false;
  const timer = move && setInterval(async () => {
    const p = await api("/api/import/progress").catch(() => null);
    if (!done && p && p.name) bringNote(T.bring.moving(p.name, p.percent));
  }, 700);
  const answer = await post(url, { ...data, move }).catch(() => ({ error: T.failed }));
  done = true;
  clearInterval(timer);
  return answer;
}

function broughtNote(got, done = state.moveIn ? T.bring.moved : T.bring.done) {
  const kept = got.find((p) => p.kept);
  return kept ? T.bring.kept(kept.name) : done(got.length);
}

function moveCheck() {
  return el("label", { class: "import-move", title: T.bring.moveHelp },
    el("input", { type: "checkbox", checked: !!state.moveIn, onchange: (e) => { setMoveIn(e.target.checked); } }), el("span", {}, T.bring.move));
}

function setMoveIn(on) {   // 왼쪽 칸과 첫 화면에 같은 체크가 있다
  state.moveIn = on;
  for (const box of document.querySelectorAll(".import-move input")) box.checked = on;
}

async function bringPath() {
  const answer = await bringHere("/api/import/path", { path: $("import-path").value.trim() });
  bringNote(answer.error || broughtNote([answer]));
  if (answer.error) return;
  $("import-path").value = "";
  await placeBrought([answer.id]);
  await refresh();
  if (answer.id) location.hash = `#/m/${answer.id}`;
}

// 파일 고르기: 이 PC의 프로그램이 탐색기 창을 띄울 수 있으면 그 창으로 고르고 복사하지 않는다(파일의 자리를 알 수 있다).
// 띄울 수 없으면 브라우저의 파일 고르기로 받아 녹화 폴더에 복사한다(웹 화면은 고른 파일의 자리를 알 수 없다).
async function openImport() {
  if (!state.options.picker) return $("import-file").click();
  if (state.picking) return;
  state.picking = true;
  bringNote(T.bring.picking);
  const answer = await bringHere("/api/import/pick", {});
  state.picking = false;
  if (answer.error) return bringNote(answer.error);
  const got = answer.picked.filter((p) => !p.error), bad = answer.picked.filter((p) => p.error);
  const problem = bad.length ? `${bad[0].name}: ${bad[0].error}` : "";
  bringNote(problem || (got.length ? broughtNote(got) : ""));
  if (!got.length) return;
  await placeBrought(got.map((p) => p.id));
  await refresh();
  const last = got.map((p) => p.id).filter(Boolean).pop();
  if (last) goTelling(`#/m/${last}`, problem, "import");
}

function renderImportBox() {   // 고르는 방법은 /api/options를 받은 뒤에 안다
  const native = !!state.options.picker;
  const picker = el("input", { type: "file", id: "import-file", multiple: true, hidden: true, accept: "audio/*,video/*,.mkv,.flac,.opus",
    onchange: (e) => { bring([...e.target.files]); e.target.value = ""; } });
  fill($("import"),   // fill은 false·null을 뺀다(replaceChildren은 글자 "false"로 넣는다)
    el("button", { type: "button", title: native ? T.bring.pickHelp : T.bring.help, onclick: openImport }, native ? T.bring.pick : T.bring.button), picker,
    (state.projects || []).length > 0 && el("label", { class: "import-place" }, el("span", {}, T.proj.place),
      placeSelect(lastPlace(), (p) => { keepPlace(p); renderImportBox(); })),
    native && moveCheck(),
    el("details", { class: "in-place" }, el("summary", {}, native ? T.bring.byPath : T.bring.inPlace),
      el("p", { class: "hint" }, native ? T.bring.pickHelp : T.bring.inPlaceHelp),
      el("div", { class: "in-place-row" },
        el("input", { type: "text", id: "import-path", "aria-label": T.bring.path, placeholder: T.bring.path, spellcheck: "false",
          onkeydown: (e) => e.key === "Enter" && bringPath() }),
        el("button", { type: "button", onclick: bringPath }, T.bring.add)),
      !native && moveCheck()),
    el("div", { id: "import-note", class: "model-note", role: "status" }));
}

function renderImport() {
  renderImportBox();
  const hasFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
  let depth = 0;
  const drop = el("div", { id: "drop", hidden: true }, T.bring.drop);
  document.body.append(drop);
  window.addEventListener("dragenter", (e) => { if (hasFiles(e)) { depth += 1; drop.hidden = false; } });
  window.addEventListener("dragleave", (e) => { if (hasFiles(e) && --depth <= 0) { depth = 0; drop.hidden = true; } });
  window.addEventListener("dragover", (e) => hasFiles(e) && e.preventDefault());
  window.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth = 0;
    drop.hidden = true;
    bring([...e.dataTransfer.files]);
  });
}

// --- 회의록을 쓰는 모델 ---

function renderModel() {
  const b = state.brain;   // 아직 모르면(앱을 막 켰다) 기다리는 글을 보인다
  const local = b && b.ollama.models.length ? b.ollama.models : [];
  const outside = outsideModels();
  const others = b ? Object.entries(outside).filter(([key, v]) => v.connected && (v.found || b.provider === key)) : [];
  const quick = !!b && ((b.provider === "ollama" && local.length > 0) || (others.length > 0 && (["none", "ollama"].includes(b.provider) || b.provider in outside)));
  const option = (provider, model, text) => el("option", { value: `${provider}|${model}`, selected: provider === b.provider && model === (b.model || "") }, text);
  const mine = quick && b.provider === "ollama" ? [...new Set([b.model, ...local])].filter(Boolean) : local;
  // 다른 회사의 모델이 없으면 전과 같은 꼴(Ollama의 모델만 한 줄로), 있으면 묶음으로 나눈다
  const options = !quick ? [] : !others.length ? mine.map((name) => option("ollama", name, name))
    : [b.provider === "none" ? option("none", "", T.model.providers.none[0]) : null,
       mine.length ? el("optgroup", { label: "Ollama" }, mine.map((name) => option("ollama", name, name))) : null,
       ...others.map(([key, v]) => el("optgroup", { label: v.name }, vendorModels(v, b.provider === key ? b.model : null).map((name) => option(key, name, vendorLabel(v, name)))))].filter(Boolean);
  const choose = (value) => {
    const [provider, model] = value.split("|");
    saveModel(provider === "none" ? { provider } : provider === b.provider ? { model } : { provider, model });
  };
  const link = (href, text, view) => el("a", { class: "model-link" + (state.view === view ? " on" : ""), href, "aria-current": state.view === view ? "page" : null }, text);
  $("model").replaceChildren(
    el("div", { class: "side-label" }, T.model.title),
    quick
      ? el("select", { id: "quick-model", "aria-label": T.model.title, onchange: (e) => choose(e.target.value) }, options)
      : el("div", { class: "model-now" }, !b ? T.model.wait : b.ready ? modelText(b.label) : T.model.none),
    state.modelNote && el("div", { class: "model-note", role: "status" }, state.modelNote),
    el("div", { class: "side-links" },
      link("#/settings", T.model.setup, "settings"),
      link("#/terms", T.terms.link, "terms"),
      el("button", { class: "link", type: "button", onclick: askQuit }, T.quit.button)),
    ...[sideVersion()].filter(Boolean));   // replaceChildren은 null을 글자로 그린다
  const made = $("minutes-made"), fresh = made && state.detail && madeBy(state.detail);   // 모델 정보가 늦게 오거나 바뀌면 회의록 위의 한 줄만 고친다
  if (fresh) made.replaceWith(fresh);
}

// 옆 칸 맨 아래의 지금 판. 앱 안이면 옆에 「업데이트 확인」(메뉴의 「업데이트…」와 같은 화면)
// 그 아래 한 줄: 만든 사람, 공식 페이지, 라이선스. 이름과 주소는 서버가 알려 준다(scribe/about.py). 바깥 링크는 브라우저로 열린다
function sideVersion() {
  const version = state.options && state.options.version;
  if (!version) return null;
  const update = shellAsk("update"), about = state.options.about;
  const outside = (href, text) => el("a", { href, target: "_blank", rel: "noopener noreferrer" }, text);
  return el("div", { class: "side-version" }, el("span", {}, T.setup.version(version)),
    sideUpdate() || (update && el("button", { class: "link", type: "button", onclick: update }, T.setup.checkUpdate)),   // 새 버전이 있으면 그 자리에 알림
    about && el("div", { class: "side-about" }, el("span", {}, about.copyright),
      outside(about.home, T.setup.officialPage), outside(about.license, T.setup.license)));
}

// --- 새 버전 알림과 환경 라벨 ---

// 새 버전이 나왔으면 작은 동그란 버튼(아래 화살표) 하나로 알린다: 옆 칸의 버전 줄 끝과, 좁은 창에서는 위 줄에. 자리를 더 차지하지 않는다
// 앱 창 안(Mac, Windows)이면 누르면 업데이트 화면이 열리고 그때까지 테두리가 돈다. 브라우저에서는 릴리스 페이지가 열린다
function updateDot() {
  const u = state.update;
  if (!u || !u.newer) return null;
  const open = shellAsk("update"), tip = T.setup.updateNew(u.latest), read = (text) => el("span", { class: "sr" }, text);   // 그림뿐인 버튼: 읽어 주는 글을 넣는다
  return open
    ? el("button", { class: "update-dot", type: "button", title: tip, onclick: (e) => { e.currentTarget.classList.add("busy"); open(); } }, read(T.setup.updateNow))
    : el("a", { class: "update-dot", href: u.page, target: "_blank", rel: "noopener noreferrer", title: tip }, read(T.setup.updateSee));
}

function sideUpdate() {
  const dot = updateDot();
  return dot && el("span", { class: "side-update", role: "status" }, dot, el("span", { class: "update-new" }, T.setup.updateNew(state.update.latest)));
}

// 서버에 묻는다(서버는 답을 몇 시간 기억하고, 설정에서 꺼 두었으면 인터넷에 묻지 않는다)
async function checkUpdate() {
  state.update = await api("/api/update").catch(() => null);
  // 버전 줄이 처음에 보이지 않는 창에도 같은 버튼을 둔다: 좁은 창은 위 줄(bar-update), 넓고 낮은 창은 옆 칸의 이름 옆(brand-update). 어느 것이 보일지는 CSS가 정한다
  for (const [id, place] of [["bar-update", (dot) => $("bar-rec").before(dot)], ["brand-update", (dot) => $("brand").after(dot)]]) {
    const old = $(id), dot = updateDot();
    if (old) old.remove();
    if (dot) {
      dot.id = id;
      place(dot);
    }
  }
  renderModel();
}

// 설정 파일에 적은 환경 라벨(예: TEST)을 앱 이름 옆에 붙인다: 테스트용 앱과 평소 쓰는 앱을 화면에서 구분한다
function applyLabel() {
  const label = state.options && state.options.label;
  for (const id of ["brand", "bar-home"]) {
    const old = $(id).querySelector(".env-badge");
    if (old) old.remove();
    if (label) $(id).append(el("span", { class: "env-badge" }, label));
  }
  document.title = label ? `Meeting Scribe ${label}` : "Meeting Scribe";
}

// --- 앱 끝내기 ---

function askQuit() {
  const started = state.brain && state.brain.started;
  const busy = state.meetings.some(activeJob);
  const stop = el("input", { type: "checkbox", checked: true });
  const always = el("input", { type: "checkbox" });
  const box = el("dialog", { class: "ask", "aria-label": T.quit.title },
    el("h2", {}, T.quit.title),
    recBusy() && el("p", {}, T.quit.recording),
    busy && el("p", {}, T.quit.busy),
    started && el("p", {}, T.quit.ollama),
    started && el("label", { class: "check" }, stop, el("span", {}, T.quit.stopToo)),
    started && el("label", { class: "check" }, always, el("span", {}, T.quit.always)),
    el("div", { class: "buttons" },
      el("button", { class: "primary", type: "button", onclick: () => quit(started ? { stop_ollama: stop.checked, remember: always.checked } : {}) }, T.quit.go),
      el("button", { type: "button", onclick: () => box.close() }, T.quit.cancel)));
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
}

async function quit(values) {
  clearTimeout(state.timer);
  clearInterval(state.poll);
  await post("/api/quit", values).catch(() => null);
  document.querySelectorAll("dialog").forEach((d) => d.close());
  $("audio").pause();
  $("app").replaceChildren(message(T.quit.done, T.quit.doneHelp));
}

async function checkModel() {
  state.modelNote = T.model.checking;
  renderModel();
  if ($("settings-note")) $("settings-note").textContent = state.modelNote;
  const r = await post("/api/brain/check").catch(() => ({ ok: false, error: T.failed }));
  state.modelNote = r.ok ? T.model.ok(modelText(r.label), r.seconds) : r.error;
  renderModel();
  if ($("settings-note")) $("settings-note").textContent = state.modelNote;
}

async function saveModel(values) {
  const v = outsideModels()[values.provider];
  const fresh = (!!v && !v.connected) || !!values.key;   // 처음 연결하는 외부 AI이거나 새 키: 저장하면서 서버가 이미 한 번 불러 봤다 (또 부르지 않는다)
  const answer = await post("/api/brain", values).catch(() => ({ error: T.failed }));
  if (answer.error) {
    state.modelNote = answer.error;
    renderModel();
    if ($("settings-note")) $("settings-note").textContent = answer.error;
    return;
  }
  state.brain = answer;
  state.draft = null;
  if (state.view === "settings") renderSettings();
  state.trModel = null;          // 번역 모델의 상태도 다시 받는다 (회의록 모델과 같게, 연결한 것)
  state.trModelAsked = false;
  if (answer.ready && !fresh) await checkModel();
  else {
    state.modelNote = fresh && answer.ready ? T.model.vendor.done(v ? v.name : answer.label) : answer.problem || T.model.saved;
    renderModel();
    if ($("settings-note")) $("settings-note").textContent = state.modelNote;
  }
}

async function startOllama() {
  $("settings-note").textContent = T.model.starting;
  const answer = await post("/api/brain/ollama/start").catch(() => ({ error: T.failed }));
  if (answer.error) return void ($("settings-note").textContent = answer.error);
  state.brain = answer;
  state.modelNote = "";
  renderModel();
  renderSettings();
}

function pulling() {
  const p = state.brain && state.brain.pull;
  return p && (p.state === "queued" || p.state === "running") ? p : null;
}

async function watchPull() {
  const before = pulling();
  state.brain = await api("/api/brain").catch(() => state.brain);
  const now = state.brain.pull;
  if (before && !pulling()) state.modelNote = now && now.state === "done" ? T.model.pulled(now.title) : `${T.model.pullFailed} ${(now && now.tail.slice(-1)[0]) || ""}`;
  renderModel();
  if (state.view === "settings") renderSettings();
  if (pulling()) setTimeout(watchPull, 1000);
}

async function pullModel(name) {
  const answer = await post("/api/brain/ollama/pull", { model: name }).catch(() => ({ error: T.failed }));
  if (answer.error) return void ($("settings-note").textContent = answer.error);
  watchPull();
}

function isRemote(url) {
  try {
    return !["localhost", "127.0.0.1", "[::1]"].includes(new URL(url).hostname);
  } catch (e) {
    return false;
  }
}

// 찾지 못한 Claude·Codex를 설정 화면이 3초마다 다시 찾는다(가벼운 /api/vendors, Ollama는 묻지 않는다).
// 앱이 켜진 채 명령줄 도구를 설치해도 앱을 다시 켜거나 화면을 다시 열 필요가 없다. 창으로 돌아올 때도 한 번 찾는다.
let vendorTimer = null;
async function checkVendors() {
  if (!state.brain || !state.brain.vendors) return;
  const got = await api("/api/vendors").catch(() => null);
  if (!got || !state.brain || !state.brain.vendors) return;
  const before = JSON.stringify(Object.values(state.brain.vendors).map((v) => v.found));
  state.brain = { ...state.brain, vendors: { ...state.brain.vendors, ...got } };
  if (JSON.stringify(Object.values(state.brain.vendors).map((v) => v.found)) !== before) {
    renderModel();
    if (state.view === "settings") renderSettings();
  }
}
function watchVendors() {
  clearTimeout(vendorTimer);
  const missing = () => state.view === "settings" && state.brain && Object.values(state.brain.vendors || {}).some((v) => !v.found);
  if (!missing()) return;
  vendorTimer = setTimeout(async () => {
    await checkVendors();
    watchVendors();
  }, 3000);
}
window.addEventListener("focus", () => checkVendors().then(watchVendors));

function renderSettings() {
  const b = state.brain;
  hidePlayer();
  if (!b) {   // 모델 상태를 아직 받지 못했다: 머리만 그리고 기다린다
    $("head").replaceChildren(back(), el("h1", {}, T.prefs.heading));
    return $("panel").replaceChildren(message(T.loading));
  }
  const d = (state.draft = state.draft || { provider: b.provider, model: b.model, base_url: b.base_url, allow_remote: b.allow_remote });
  const set = (key, value, redraw) => {
    state.touched = true;
    d[key] = value;
    if (redraw) renderSettings();
  };
  const services = b.services || {}, vendors = outsideModels();
  const pick = (p) => {   // 연결 방식을 바꾼다. 외부 AI와 나머지는 모델 이름이 서로 통하지 않는다
    if (vendors[p] || vendors[d.provider]) d.model = b.provider === p ? b.model : vendors[p] ? vendors[p].default : "";
    d.key = "";          // 넣던 키를 다른 곳으로 보내지 않는다
    d.typed = false;
    set("provider", p, true);
  };
  // "api": API 키로 쓰는 서비스들은 한 줄로 두고, 어느 서비스인지는 아래에서 고른다 (쓰던 것 → 연결한 것 → 첫째)
  const kindOf = (p) => (p in services ? "api" : p);
  const firstService = () => (b.provider in services ? b.provider : Object.keys(services).find((k) => services[k].connected) || Object.keys(services)[0]);
  const kinds = Object.keys(T.model.providers).filter((p) => (p !== "command" || b.command) && (p in vendors || !["claude", "codex"].includes(p)) && (p !== "api" || firstService()));
  const radios = kinds.map((p) => el("label", { class: "radio" },
    el("input", { type: "radio", name: "provider", value: p, checked: kindOf(d.provider) === p, onchange: () => pick(p === "api" ? firstService() : p) }),
    el("span", {}, el("strong", {}, T.model.providers[p][0]), el("span", { class: "hint" }, T.model.providers[p][1]))));
  const text = (key, label, placeholder) => el("label", { class: "field wide" }, el("span", {}, label),
    el("input", { type: "text", value: d[key] || "", placeholder: placeholder || "", spellcheck: "false", oninput: (e) => {
      set(key, e.target.value.trim());
      if (key === "base_url" && $("remote-check")) $("remote-check").hidden = !isRemote(d.base_url);   // 이 PC가 아닌 주소일 때만 묻는다
    } }));
  const K = T.model.service;
  const keyField = (saved, label) => el("label", { class: "field wide" }, el("span", {}, label),   // 보관한 키는 서버가 돌려주지 않는다: 있다는 것만 안다
    el("input", { id: "api-key", type: "password", autocomplete: "off", spellcheck: "false", value: d.key || "", placeholder: saved ? K.saved : "",
      oninput: (e) => set("key", e.target.value.trim()) }));
  const fields = [];
  if (d.provider === "ollama") {
    const o = b.ollama;
    if (!o.running) {
      fields.push(el("p", { class: "notice" }, o.installed ? T.model.notRunning : T.model.notInstalled));
      if (o.installed) fields.push(el("div", { class: "buttons" }, el("button", { type: "button", onclick: startOllama }, T.model.start)));
    } else if (pulling()) {
      const p = pulling(), pct = percent(p);
      fields.push(el("div", { class: "working-row" }, el("progress", pct === null ? {} : { max: "100", value: String(pct) }),
        el("span", { class: "working-text", role: "status" }, T.model.pulling(p.title, pct)),
        el("button", { type: "button", onclick: () => cancel(p.id).then(watchPull) }, T.run.cancel)));
    } else if (!o.models.includes(b.recommended)) {
      fields.push(el("div", { class: "buttons" },
        el("button", { type: "button", onclick: () => pullModel(b.recommended) }, T.model.pull(b.recommended)),
        el("span", { class: "hint" }, T.model.pullHelp)));
    }
    if (o.models.length) {
      const names = [...new Set([d.model, ...o.models])].filter(Boolean);
      fields.push(el("label", { class: "field wide" }, el("span", {}, `${T.model.name} · ${T.model.recommended(b.recommended)}`),
        el("select", { onchange: (e) => set("model", e.target.value) }, names.map((n) => el("option", { value: n, selected: n === d.model }, n)))));
      if (!d.model) d.model = o.models.includes(b.recommended) ? b.recommended : names[0];
    } else fields.push(text("model", `${T.model.name} · ${T.model.recommended(b.recommended)}`, b.recommended));
    fields.push(text("base_url", T.model.address, T.model.addressDefault));
  } else if (d.provider === "openai") {
    const saved = b.key_saved && b.base_url === (d.base_url || "");
    fields.push(text("model", T.model.name), text("base_url", T.model.address, "http://127.0.0.1:1234/v1"), keyField(saved, K.keyMaybe));
    if (saved) fields.push(el("div", { class: "buttons" }, el("button", { type: "button", onclick: () => vendorSet("openai", false) }, K.forget)));
  } else if (d.provider === "command") {
    fields.push(el("label", { class: "field wide" }, el("span", {}, T.model.command), el("code", {}, b.command)), el("p", { class: "hint" }, T.model.commandHelp));
  } else if (services[d.provider]) {
    const v = services[d.provider], V = T.model.vendor, known = [...v.models, ...v.more];
    const typed = d.typed || (!!d.model && !known.includes(d.model)), option = (n) => el("option", { value: n, selected: !typed && n === d.model }, n);
    fields.push(
      el("label", { class: "field wide" }, el("span", {}, K.which),
        el("select", { id: "api-service", onchange: (e) => pick(e.target.value) },
          Object.entries(services).map(([key, s]) => el("option", { value: key, selected: key === d.provider }, s.connected ? K.on(s.name) : s.name)))),
      el("p", { class: "notice" }, !v.connected ? V.notYet : b.provider === d.provider ? V.inUse : V.connected),
      keyField(v.connected, K.key),
      el("p", { class: "hint" }, K.keep, " ", el("a", { href: v.key_page, target: "_blank", rel: "noopener noreferrer" }, K.page(v.name))),
      el("label", { class: "field wide" }, el("span", {}, T.model.name),
        el("select", { id: "api-model", onchange: (e) => {
          d.typed = e.target.value === "";
          set("model", e.target.value, true);
          if (d.typed && $("api-model-name")) $("api-model-name").focus();
        } }, v.models.map(option), v.more.length ? el("optgroup", { label: K.more }, v.more.map(option)) : null, el("option", { value: "", selected: typed }, K.type))));
    if (typed) {
      const field = text("model", K.typeName, v.default);
      field.querySelector("input").id = "api-model-name";
      fields.push(field);
    }
    fields.push(el("p", { class: "hint" }, K.cost), d.provider === "gemini-api" ? el("p", { class: "hint" }, K.gemini) : null);
  } else if (vendors[d.provider]) {
    const v = vendors[d.provider], V = T.model.vendor;
    fields.push(el("p", { class: "notice" }, !v.found ? V.none(v.name) : !v.connected ? V.notYet : b.provider === d.provider ? V.inUse : V.connected));
    if (v.found) {
      fields.push(el("label", { class: "field wide" }, el("span", {}, T.model.name),
        el("select", { onchange: (e) => set("model", e.target.value) },
          vendorModels(v, d.model).map((n) => el("option", { value: n, selected: n === (d.model || "") }, vendorLabel(v, n))))));
    }
  }
  const vendorNow = vendors[d.provider];
  if (vendorNow) fields.push(el("p", { class: "hint" }, T.model.passes));
  if (d.provider === "ollama" || d.provider === "openai") {
    fields.push(el("label", { class: "check", id: "remote-check", hidden: !isRemote(d.base_url) },
      el("input", { type: "checkbox", checked: d.allow_remote, onchange: (e) => set("allow_remote", e.target.checked) }), el("span", {}, T.model.remote)));
  }
  const values = () => (d.provider === "none" || d.provider === "command" ? { provider: d.provider }
    : { provider: d.provider, model: d.model || "", ...(d.key ? { key: d.key } : {}),
        ...(vendorNow ? {} : { base_url: d.base_url || "", allow_remote: !!d.allow_remote && isRemote(d.base_url) }) });
  const save = async (e) => {
    const button = e.currentTarget;
    if (d.key || (vendorNow && !vendorNow.connected)) {   // 처음 고르거나 새 키이면 저장하면서 한 번 불러 본다: 기다리는 동안 알린다
      state.modelNote = vendorNow ? T.model.vendor.checking(vendorNow.name) : T.model.checking;
      if ($("settings-note")) $("settings-note").textContent = state.modelNote;
    }
    button.disabled = true;   // 기다리는 동안 두 번 부르지 않게
    await saveModel(values());
    button.disabled = false;
  };
  $("head").replaceChildren(back(), el("h1", {}, T.prefs.heading));
  $("panel").replaceChildren(el("article", { class: "settings" },
    el("h2", {}, T.model.heading), el("p", { class: "meta" }, T.model.intro),
    el("div", { class: "radios", role: "radiogroup", "aria-label": T.model.heading }, radios),
    ...fields,
    el("div", { class: "buttons" },
      // 단추는 하나: 고른 것을 저장하고 한 번 불러 본다(「연결하기」가 확인까지 한다). 쓰지 않음은 부를 것이 없어 「저장」
      el("button", { class: "primary", type: "button", disabled: !!vendorNow && !vendorNow.found, onclick: save }, d.provider === "none" ? T.model.saveNone : T.model.save),
      vendorNow && vendorNow.connected ? el("button", { type: "button", onclick: () => vendorSet(d.provider, false) }, T.model.vendor.disconnect) : null),
    el("p", { id: "settings-note", class: "settings-note", role: "status" }, state.modelNote),
    el("p", { class: "hint" }, T.model.config(b.config))),
    el("article", { class: "settings", id: "places" }));
  renderPlaces();
}

async function vendorSet(name, on) {   // 연결을 확인하거나(그 도구를 한 번 불러 본다: 수 초) 끊는다. 회의록을 쓰는 모델은 바꾸지 않는다
  const v = outsideModels()[name];   // 없으면 OpenAI 호환 서버의 키를 지우는 것
  const say = (text) => { state.modelNote = text; if ($("settings-note")) $("settings-note").textContent = text; };
  say(on ? T.model.vendor.checking(v.name) : "");
  const got = await post("/api/vendors", { name, on }).catch(() => ({ error: T.failed }));
  if (got.error) return say(got.error);
  state.brain = got;
  state.trModel = null;          // 번역 모델의 상태도 다시 받는다
  state.trModelAsked = false;
  if (state.draft) state.draft.key = "";
  state.modelNote = !v ? T.model.service.forgot : on ? T.model.vendor.done(v.name) : T.model.vendor.gone(v.name);
  renderModel();
  if (state.view === "settings") renderSettings();
}

// --- 듣기 ---

function note(text) {
  const fixed = { preparing: T.preparing, failed: T.prepareFailed }[state.audio];
  $("player-note").textContent = text || fixed || "";
  // 듣기용 파일이 있으면 바로 틀 수 있게 걸어 두고, 없으면 만들기 시작하는 단추를 보인다
  const audio = $("audio"), ready = state.audio === "ready";
  audio.hidden = !ready;
  $("player-start").hidden = ready || state.audio === "preparing" || state.audio === "none";
  if (ready && state.id && !audio.getAttribute("src")) audio.setAttribute("src", `/api/meetings/${state.id}/audio`);
  // 녹화의 길이와 크기: 틀기 전에도 보인다. 틀 수 있게 되면 길이는 재생 막대가 보이므로 크기만
  const d = state.detail, info = $("player-info");
  const parts = d && state.audio !== "none" ? [!ready && d.length != null && clock(d.length), d.size != null && fileSize(d.size)].filter(Boolean) : [];
  info.textContent = parts.join(" · ");
  info.title = T.mediaInfo;
  info.hidden = !parts.length;
}

// --- 화면 보기: 영상은 소리 없이 틀고, 듣기용 소리(#audio)의 시각을 따라간다 ---
// 녹화 파일을 그대로 틀면 첫 소리 트랙(PC 소리)만 나와 내 마이크가 빠진다. 그래서 소리는 섞어 둔 듣기용 파일이 맡는다.

function hidePlayer() {   // 회의가 아닌 화면에서는 듣기 막대와 영상 칸을 치운다 (회의로 돌아오면 다시 편다)
  $("player").hidden = true;
  $("screen").hidden = true;
}

function showScreen(on) {
  const d = state.detail, video = $("video"), can = !!(d && d.video && state.audio !== "none");
  const open = !!on && can, changed = open !== !!state.screen;
  state.screen = open;
  $("screen").hidden = !open;
  $("player-screen").hidden = !can;
  $("player-screen").textContent = open ? T.screen.hide : T.screen.show;
  if (!open) return video.pause();
  if (!video.getAttribute("src")) video.setAttribute("src", `/api/meetings/${state.id}/video`);
  if (changed) {
    $("screen-note").textContent = "";
    syncScreen(true);
  }
}

function syncScreen(jump) {
  const audio = $("audio"), video = $("video");
  if (!state.screen || !video.getAttribute("src")) return;
  if (video.playbackRate !== audio.playbackRate) video.playbackRate = audio.playbackRate;
  if (jump || Math.abs(video.currentTime - audio.currentTime) > 0.3) video.currentTime = audio.currentTime;
  if (audio.paused && !video.paused) video.pause();
  else if (!audio.paused && video.paused) video.play().catch(() => null);
}

function pressScreen() {   // 영상을 누르면 소리를 틀거나 멈춘다 (영상은 따라온다)
  const audio = $("audio");
  if (state.audio !== "ready") return playAt(0);
  if (audio.paused) audio.play().catch(() => note(T.pressPlay));
  else audio.pause();
}

function seek(t) {
  const audio = $("audio");
  const go = () => {
    audio.currentTime = t;
    audio.play().catch(() => note(T.pressPlay));
  };
  if (!audio.getAttribute("src")) audio.setAttribute("src", `/api/meetings/${state.id}/audio`);
  if (audio.readyState >= 1) go();
  else audio.addEventListener("loadedmetadata", go, { once: true });
}

function setAudio(value) {
  state.audio = value;
  note();
  if (value !== "preparing") {
    clearInterval(state.poll);
    state.poll = null;
  }
  if (value === "ready" && state.seek !== null) {
    const t = state.seek;
    state.seek = null;
    seek(t);
  }
}

async function playAt(t, until) {
  state.stopAt = until === undefined ? null : until;   // 표본은 그 사람의 말이 끝나는 곳에서 멈춘다
  if (state.audio === "ready") return seek(t);
  state.seek = t;
  const id = state.id;
  if (state.audio !== "preparing") {
    setAudio((await api(`/api/meetings/${id}/audio/prepare`, { method: "POST" })).state);
  }
  if (state.audio === "preparing" && !state.poll) {
    state.poll = setInterval(async () => {
      const answer = await api(`/api/meetings/${id}/audio/status`).catch(() => null);
      if (answer && id === state.id) setAudio(answer.state);
    }, 700);
  }
}

function follow() {
  const now = $("audio").currentTime;
  if (state.stopAt !== null && now >= state.stopAt) {
    state.stopAt = null;
    $("audio").pause();
  }
  if (!state.paragraphs.length || !state.detail) return;
  const lines = state.detail.transcript;
  let at = -1;
  for (let i = 0; i < lines.length && lines[i].t <= now; i++) at = i;
  state.paragraphs.forEach((node, i) => node.classList.toggle("now", i === at));
}

// --- 길 ---

async function route() {
  const [, id, tab] = location.hash.match(/^#\/m\/([0-9a-f]{16})(?:\/(\w+))?$/) || [];
  keepDraft();
  const [, master] = location.hash.match(/^#\/terms(?:\/(.+))?$/) || [];
  const [recording, mode] = location.hash.match(/^#\/record(?:\/(audio|video))?$/) || [];
  const fixed = { "#/settings": "settings", "#/setup": "setup" }[location.hash] || (recording ? "record" : null);
  const view = fixed || (location.hash.startsWith("#/terms") ? "terms" : "meeting");
  if (view !== "setup") clearTimeout(rec.setupTimer);
  if (view !== state.view && state.modelNote) {   // 화면을 옮기면 지난 확인 결과는 지운다
    state.modelNote = "";
    renderModel();
  }
  if (view !== state.view || view !== "meeting" || id !== state.id) $("main").scrollTop = 0;   // 좁은 창: 다른 화면은 처음부터 (같은 회의의 탭은 toTop)
  if (view !== "settings") state.draft = null;   // 설정에서 고르던 것(넣던 API 키도)을 들고 있지 않는다
  state.view = view;
  renderModel();   // 왼쪽 아래 메뉴에 지금 화면을 표시한다
  if (view !== "meeting") {   // 회의는 그대로 둔 채 다른 화면을 본다
    renderList();
    if (view === "setup") return routeSetup();
    if (view === "record") return routeRecord(mode || "audio");
    if (view === "settings") {
      Object.assign(state, { draft: null, touched: false });
      rec.prefNote = "";
      renderSettings();   // 아는 것으로 먼저 그리고, 새로 받은 것으로 다시 그린다 (Ollama가 없으면 모델 상태를 받는 데 1~2초 걸린다)
      const [brain, options, places] = await Promise.all([api("/api/brain").catch(() => state.brain),
        api("/api/options").catch(() => state.options), api("/api/locations").catch(() => rec.places)]);
      Object.assign(state, { brain, options });
      rec.places = places;
      if (state.view !== "settings") return;
      if (!state.touched) state.draft = null;   // 그사이 고친 것이 없으면 새로 받은 값으로 보인다
      if (movingJob()) watchPlaces();
      renderModel();
      renderSettings();
      if (pulling()) watchPull();
      watchVendors();
      return;
    }
    state.options = await api("/api/options").catch(() => state.options);
    const name = master ? decodeURIComponent(master) : null;
    if (!name && location.hash === "#/terms" && state.options.masters.length) {   // 이름 없이 오면 첫 마스터를 연다
      return location.replace(`#/terms/${encodeURIComponent(state.options.masters[0])}`);
    }
    state.terms = name ? await api(`/api/terms?name=${encodeURIComponent(name)}`).then((t) => (t.error ? { name, error: t.error } : t)).catch(() => ({ name, error: T.failed })) : null;
    const kept = state.kept;
    if (kept && state.terms && !state.terms.error && kept.name === name && kept.text !== state.terms.text) {
      Object.assign(state.terms, { draft: kept.text, note: T.terms.unsaved });
    }
    return renderTerms();
  }
  state.terms = null;
  if (id !== state.id) {
    clearInterval(state.poll);
    Object.assign(state, { id: id || null, detail: null, audio: "none", seek: null, poll: null, refused: "", said: {}, stopAt: null, renaming: false });
    const audio = $("audio"), video = $("video");
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    state.screen = false;
    video.pause();
    video.removeAttribute("src");
    video.load();
    $("screen").hidden = true;
    if (id) {
      try {
        state.detail = await api(`/api/meetings/${id}`);
        state.audio = state.detail.audio;
      } catch (e) {
        if (e.message === "locked") return;
        renderList();
        $("head").replaceChildren();
        $("panel").replaceChildren(message(e.message === "404" ? T.gone : T.failed));
        return;
      }
    }
  }
  renderList();
  const fallback = state.detail && !state.detail.minutes ? "transcript" : "minutes";
  state.tab = tab in T.tabs ? tab : fallback;
  renderMeeting();
}

async function start() {
  $("audio").addEventListener("timeupdate", follow);
  $("player-start").textContent = T.listen;
  $("player-start").addEventListener("click", () => playAt(0));
  $("player-screen").addEventListener("click", () => showScreen((state.wantScreen = !state.screen)));
  for (const name of ["play", "pause", "ratechange", "timeupdate"]) $("audio").addEventListener(name, () => syncScreen(false));
  $("audio").addEventListener("seeked", () => syncScreen(true));
  $("video").addEventListener("click", pressScreen);
  $("video").addEventListener("loadedmetadata", () => syncScreen(true));
  $("video").addEventListener("error", () => { if (state.screen) $("screen-note").textContent = T.screen.failed; });
  renderImport();
  startBar();
  window.addEventListener("hashchange", route);
  try {
    state.meetings = await api("/api/meetings");
    await loadProjects();
    state.options = await api("/api/options");
    useTextFor(state.options.platform);   // Windows에서 달라지는 글 (text.ko.js)
    renderLang();
    applyLabel();
    renderImportBox();
    rec.status = await api("/api/record");
    renderModel();
    renderRecord();
    watchRecord();
    checkUpdate();   // 기다리지 않는다
    setInterval(checkUpdate, 6 * 3600 * 1000);
    api("/api/brain").then((brain) => {   // 기다리지 않는다: Ollama가 없으면 답이 1~2초 늦다
      state.brain = brain;
      renderModel();
      if (state.view === "settings") renderSettings();
      else if (state.view === "meeting" && !state.detail) renderMeeting();
      else if (state.view === "meeting") renderActions();   // 모델이 없으면 「받아쓰기만」이 앞에 온다
    }).catch(() => null);
  } catch (e) {
    if (e.message !== "locked") $("panel").replaceChildren(message(T.failed));
    return;
  }
  if (!location.hash && state.meetings.length) location.replace(`#/m/${state.meetings[0].id}`);
  else if (!location.hash && (await firstRun())) location.replace("#/setup");
  else route();
  schedule();
}

start();
