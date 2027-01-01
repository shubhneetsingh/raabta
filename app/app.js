"use strict";
const $ = id => document.getElementById(id);
const STORE = "raabta-device", PHONE = "raabta-phone", AGENTS = "raabta-agents";
for (const old of Object.keys(localStorage)) { // what this browser kept under an earlier name of the app moves over once
  const now = old.replace(/^[a-z]+-(device|phone|agents|alerts)$/, "raabta-$1");
  if (now !== old) { if (!localStorage.getItem(now)) localStorage.setItem(now, localStorage.getItem(old)); localStorage.removeItem(old); }
}
const OPEN = ["ringing", "answered", "waiting_for_owner"];
let line = null, offline = "", state = null, lastText = "", timer = 0;
const ui = {tab: "home", project: "", sheet: false, filter: "all", picked: new Set(), to: "", write: 0, sure: "", facts: false, wide: new Set(), count: 40, allTalks: false, day: 0, dayWide: new Set(), each: false, eachWide: new Set(), join: null, plan: null};

// ---- drawing: a screen is described again, and only what differs is changed. So nothing flickers, and focus, typing and scrolling stay.
// Text always goes in as text, never as HTML: agents' words must not be able to run anything here.
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "key") e.dataset.key = v;
    else if (k === "do") e.dataset.do = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  if (tag === "button" && !e.type.startsWith("s") || tag === "button" && !e.hasAttribute("type")) e.type = "button";
  e.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
const DRAWN = {play: "M8 5.5v13l11-6.5z", image: "M4 5h16v14H4zM4 16l5-5 4 4 2.5-2.5L20 17M15.5 9.5v.01", sound: "M9 18V6l10-2v12M9 18a2.5 2.5 0 11-5 0 2.5 2.5 0 015 0zM19 16a2.5 2.5 0 11-5 0 2.5 2.5 0 015 0z", close: "M6 6l12 12M18 6L6 18", plus: "M12 5v14M5 12h14", back: "M15 5l-7 7 7 7", tick: "M6 12l4 4 8-8", next: "M9 5l7 7-7 7", info: "M12 11v6M12 7.5v.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"};
function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); p.setAttribute("d", DRAWN[name]);
  s.append(p);
  return s;
}
function same(a, b) {
  return a.nodeType === b.nodeType && a.nodeName === b.nodeName && (a.nodeType !== 1 || (a.dataset.key || "") === (b.dataset.key || ""));
}
function morph(now, next) {
  if (now.nodeType !== 1) { if (now.data !== next.data) now.data = next.data; return; }
  for (const a of [...now.attributes]) if (!next.hasAttribute(a.name) && a.name !== "open") now.removeAttribute(a.name);
  for (const a of next.attributes) if (now.getAttribute(a.name) !== a.value && a.name !== "open") now.setAttribute(a.name, a.value);
  if (now.nodeName !== "TEXTAREA") fill(now, [...next.childNodes]);
}
function fill(box, next) {
  const keyed = new Map();
  for (const k of box.children) if (k.dataset?.key && !k.leaving) keyed.set(k.dataset.key, k);
  let at = box.firstChild;
  for (const n of next.flat(9).filter(x => x !== null && x !== undefined && x !== false)) {
    while (at && at.leaving) at = at.nextSibling;
    const node = typeof n === "string" ? document.createTextNode(n) : n, key = node.nodeType === 1 && node.dataset?.key, old = key ? keyed.get(key) : at;
    if (old && same(old, node)) {
      if (old === at) at = at.nextSibling; else box.insertBefore(old, at);
      if (key) keyed.delete(key);
      if (old !== node) { morph(old, node); old.seen = node.seen; }
    } else box.insertBefore(node, at);
  }
  while (at) { const gone = at; at = at.nextSibling; if (!gone.leaving) gone.remove(); }
}
function rows(box, items, make) { // items: [key, what it shows]. A row that shows the same as before is not even described again
  const old = new Map();
  for (const k of box.children) if (k.dataset.key) old.set(k.dataset.key, k);
  fill(box, items.map(([key, shows, item]) => {
    const seen = JSON.stringify(shows), had = old.get(String(key));
    if (had && had.seen === seen && !had.leaving) return had;
    const e = make(item);
    e.seen = seen;
    return e;
  }));
}
const calm = matchMedia("(prefers-reduced-motion: reduce)");
function leave(e) { // a card you answered folds away instead of vanishing
  if (!e || e.leaving) return;
  e.leaving = true; e.inert = true;
  if (calm.matches || !e.offsetHeight) return e.remove();
  const s = getComputedStyle(e);
  e.style.overflow = "hidden";
  const a = e.animate([{height: s.height, opacity: 1, marginTop: s.marginTop, paddingTop: s.paddingTop, paddingBottom: s.paddingBottom}, {height: 0, opacity: 0, marginTop: 0, paddingTop: 0, paddingBottom: 0}],
    {duration: 220, easing: "cubic-bezier(.2,.85,.25,1)"});
  a.onfinish = a.oncancel = () => e.remove();
}
let toastTimer = 0;
function toast(text) {
  $("toast").textContent = text; $("toast").className = "on";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $("toast").className = ""; }, 2600);
}

// ---- words and names
const real = n => { const a = n.split(":")[0]; return a[0].toUpperCase() + a.slice(1); }; // the program on your PC
const nick = n => state?.agents?.find(a => a.name === n.split(":")[0])?.nick;
const app = n => nick(n) || real(n); // who it is for you
const both = n => nick(n) ? `${nick(n)} (${real(n)})` : real(n);
const chat = n => (state?.chats || []).find(c => c.address === n);
const label = n => n === "owner" ? "You" : n.includes(":new-") ? "New chat" : !n.includes(":") ? app(n) : chat(n)?.title || state?.names?.[n] || "A chat in " + real(n);
const kin = n => n.split(":")[0];
const crowd = (w, n) => n.includes(":") && !!w && w.members.filter(m => kin(m) === kin(n)).length > 1; // the project has several chats of this AI
const brief = t => t.length > 28 ? t.slice(0, 27).trimEnd() + "\u2026" : t;
const called = (w, n) => crowd(w, n) ? `${app(n)} (${brief(label(n))})` : app(n); // then the chat's name says which one
const AI = a => ["claude", "antigravity", "muse", "cursor", "codex"].includes(a) ? "ai-" + a : "ai-x" + [...a].reduce((n, c) => n + c.charCodeAt(0), 0) % 5; // colour class
const badge = n => { const a = n.split(":")[0]; return h("span", {class: "badge " + (a === "owner" ? "you" : AI(a)), "aria-hidden": "true"}, a === "owner" ? "You" : (([one, two = ""]) => one.toUpperCase() + two)([...app(a)])); }; // the first letters of the name you know it by
const list = names => names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names.at(-1);
const TIME = new Intl.DateTimeFormat([], {hour: "numeric", minute: "2-digit"}), DAY = new Intl.DateTimeFormat([], {day: "numeric", month: "short"}); // made once: making one is slow
const clock = t => {
  const d = new Date(t * 1000), time = TIME.format(d);
  return d.toDateString() === new Date().toDateString() ? time : DAY.format(d) + ", " + time;
};
const minutes = t => { const m = Math.max(1, Math.round((Date.now() / 1000 - t) / 60)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };
const cap = s => s[0].toUpperCase() + s.slice(1);
const say = e => e.message === "offline" ? line ? "Not sent. This phone has no connection right now." : "Not sent. RAABTA isn't answering." : cap(e.message) + (/[.!?]$/.test(e.message) ? "" : ".");
const ownWords = t => /^You (?:lead|work alone on) the project [^]*?\n\nWhat the owner wants:\n([^]*?)\n\n(?:You work on it together with:|Nobody else works on it)/.exec(t)?.[1] // your own words, without what is added for the AI
  ?? /^Claude can't do this step, so the owner gives it to you[^]*?What Claude asked the owner:\n([^]*?)\n\n(?:Folder: |What Claude prepared)/.exec(t)?.[1]?.replace(/^/, "Do this step for Claude: ")
  ?? /^You join the project [^]*?\n\nWhat the owner wants(?: from you)?:\n([^]*?)\n\nYou work on it together with:/.exec(t)?.[1]
  ?? (/^The owner pressed (Stop|Continue) for /.test(t) ? /pressed (\w+)/.exec(t)[1] : /^From now on, work together by yourselves on /.test(t) ? "Work together by yourselves from now on." : /^From now on, no longer work together by yourselves on /.test(t) ? "Ring each other only when I ask or when it is needed." : t.split(/\n\n(?:About working together on |What the owner decided since your last call:)/)[0]);
const windows = p => p.replace(/\//g, "\\");
const last = p => windows(p).split("\\").pop();

// ---- the line to the PC
async function api(path, body) {
  if (line) {
    const late = setTimeout(() => toast("Still sending"), 2000); // so that a tap never seems to do nothing
    return line.call(path.slice(5), body).finally(() => clearTimeout(late));
  }
  let r;
  try {
    r = await fetch(path, {method: body ? "POST" : "GET", body: body && JSON.stringify(body),
      headers: {"Content-Type": "application/json", "X-Device": localStorage.getItem(STORE) || ""}});
  } catch { throw new Error("offline"); }
  const d = await r.json();
  if (r.status === 403) { signIn("This device is not signed in."); throw new Error("signed out"); }
  if (!r.ok) throw new Error(d.error);
  return d;
}

function signIn(why) {
  clearTimeout(timer);
  localStorage.removeItem(STORE);
  $("app").hidden = true;
  $("signin").hidden = false;
  $("signin-text").textContent = why + " On your PC, open the RAABTA folder and double-click \"Open RAABTA\".";
}

let lost = 0;
function relayStatus(s) { // a line that is back within moments isn't mentioned: the message would push the buttons away under your finger
  if (state && !state.early && !offline && !s.pc && !s.refused) lost ||= setTimeout(() => { lost = 0; showStatus(s); }, 3000);
  else { clearTimeout(lost); lost = 0; showStatus(s); }
}
function showStatus(s) { // on a phone: what the line to the PC looks like
  if (!state) state = {early: true, paused: false, calls: [], works: [], projects: [], agents: JSON.parse(localStorage.getItem(AGENTS) || "[]").map(name => ({name, status: "away"}))};
  if (!s.pc) state.agents.forEach(a => { a.status = "away"; });
  $("signin").hidden = true; $("app").hidden = false;
  offline = s.refused ? "This phone isn't paired any more. On your PC, open the app, go to Settings and choose Add a phone."
    : !s.connected ? "Connecting to your PC." : !s.pc ? `Your PC is offline${s.seen ? ", last seen " + clock(s.seen / 1000) : ""}. New messages wait for it, up to 24 hours.` : "";
  if (s.pc && !alertsChecked && localStorage.getItem(ALERTS)) { // the phone's address for alerts can change, so confirm it
    alertsChecked = true;
    subscribe(false).catch(() => { alertsChecked = false; });
  }
  draw();
}

async function refresh() {
  if (line) return;
  clearTimeout(timer);
  try {
    const next = await api("/app/state"), text = JSON.stringify(next), was = offline;
    $("signin").hidden = true; $("app").hidden = false;
    offline = "";
    if (text !== lastText || was) { lastText = text; take(next); }
  } catch (e) {
    if (e.message === "signed out") return;
    if (state) { offline = "RAABTA isn't answering. It restarts by itself within 2 minutes."; draw(); }
    else { $("signin").hidden = false; $("signin-text").textContent = "RAABTA isn't answering. Trying again."; }
  }
  clearTimeout(timer);
  timer = setTimeout(refresh, document.hidden ? 15000 : 2000);
}

function take(next) { // news from the PC
  state = next;
  state.works ||= []; state.projects ||= []; state.folders ||= [];
  const ids = new Set(state.calls.filter(c => c.state === "waiting_for_owner").map(c => "c" + c.id));
  for (const k of gone) if (k[0] === "c" && !ids.has(k)) gone.delete(k); // the PC has it, so nothing needs hiding any more
  echoes = echoes.filter(e => !state.calls.some(c => c.sender === "owner" && e.to.includes(c.receiver) && c.message === e.text && c.created > e.at - 60));
  draw();
}

// ---- what is going on
const HIDDEN = "Sent, but a password or key in it was hidden. Type it yourself where it is needed";
let gone = new Set(), errors = new Map(), echoes = [], busy = new Set();
const boards = () => state.projects.map(p => ({...p, key: "b" + p.id, board: true}));
const works = () => [...state.works.map(w => ({...w, key: "w" + w.id})), ...boards()];
const title = n => n.includes(":") ? label(n) : state.agents.find(a => a.name === n)?.main || app(n); // a main chat by the name it has in its app
const find = key => { // a project, or the talk with chats that are in no project: its key names them, so it can always be answered
  if (key[0] !== "o") return works().find(w => w.key === key);
  const members = key.slice(1).split("+");
  return {key, members, other: true, name: members.length > 1 ? list(members.map(app)) : title(members[0])};
};
const placeOf = n => { const all = works().filter(w => !w.board && w.members.includes(n)); return all.length && (n.includes(":") || all.length === 1) ? all[0].key : "o" + n; }; // where you read what a chat says
const between = c => [...new Set([c.sender, c.receiver])].filter(n => n !== "owner").sort().join("+");
function talks() { // newest first
  if (!sorted.has("talks")) { const all = works(), t = new Map(); for (const c of state.calls) if (!all.some(x => inside(x, c)) && !between(c).includes(":new-")) { const k = "o" + between(c); t.delete(k); t.set(k, 1); } sorted.set("talks", [...t.keys()].reverse()); }
  return sorted.get("talks").map(find);
}
// The PC says which project a call belongs to: Muse has one line, so who talks doesn't tell. Only a task list still goes by who talks.
const inside = (w, c) => { if (!w.board) return c.work === w.id; const a = [c.sender, c.receiver], fits = n => n === "owner" || w.members.includes(n) || (n.includes(":new-") && a.some(x => w.members.includes(x))); return a.every(fits); };
let sorted = new Map(); // which calls belong to which project, worked out once for each drawing
const callsOf = w => {
  if (!sorted.has(w.key)) { const all = w.other && works(); 
    const lists = boards(), task = c => c.kind === "task" || state.calls.some(x => x.id === c.task && x.kind === "task"); // the same chats can also have a task list, which has its own page
    sorted.set(w.key, state.calls.filter(c => w.other ? "o" + between(c) === w.key && !all.some(x => inside(x, c)) : inside(w, c) && (w.board || !lists.length || !task(c) || !lists.some(b => inside(b, c))))); }
  return sorted.get(w.key);
};
const waiting = () => state.calls.filter(c => c.state === "waiting_for_owner" && !gone.has("c" + c.id));
const boardNeeds = p => p.state === "asking" || p.lead_late || p.tasks.some(t => t.asked === 2 || t.late);

const stuck = () => (state.stuck || []).filter(s => !gone.has("s" + s.id)); // Claude waits for a click on Allow
const alive = m => state.live?.[m]; // an older RAABTA on the PC doesn't tell
function standing(w) { // {is: work | held | rest, by, text}
  const allow = stuck().find(s => w.members.includes(s.chat));
  if (allow) return {is: "held", by: allow.chat, text: `${called(w, allow.chat)} waits for you to press Allow`, word: "Press Allow"};
  if (w.stopped) { const slow = w.stopped.waits[0]; return {is: slow ? "work" : "rest", by: slow, text: slow ? `${called(w, slow)} is stopping` : "Stopped by you", word: slow ? "Stopping" : "Stopped"}; }
  const calls = callsOf(w), ask = calls.find(c => c.state === "waiting_for_owner" && !gone.has("c" + c.id));
  if (ask) return {is: "held", by: ask.receiver === "owner" ? ask.sender : ask.receiver, text: ask.receiver === "owner" ? `${called(w, ask.sender)} waits for your answer` : ask.silent ? `${called(w, ask.receiver)} isn't answering`
    : ask.receiver.includes(":new-") ? `Confirm the new ${real(ask.receiver)} chat on your PC` : "A call waits for your OK", word: ask.receiver === "owner" ? "Asks you" : ask.silent ? "Not answering" : "Waiting for you"};
  if (w.board && boardNeeds(w)) return {is: "held", by: w.lead, text: w.state === "asking" ? "The task list waits for your OK" : "A task needs you", word: "Waiting for you"};
  const empty = w.members.find(m => m.includes(":new-"));
  if (w.waits && empty) return {is: "held", by: empty, text: `Needs a chat in ${real(empty)}`, word: "No chat yet"};
  const work = calls.filter(c => c.state === "answered" && c.kind !== "stop" && !c.stopped).at(-1), hold = calls.filter(c => c.stopped).at(-1), ring = calls.filter(c => c.state === "ringing" && !c.held).at(-1);
  if (state.paused && (work || ring)) return {is: "rest", text: "Paused", word: "Paused"};
  if (work?.unread) return {is: "work", by: work.receiver, text: `${called(w, work.receiver)} hasn't started yet`, word: "Not started"};
  const live = w.board ? [] : w.members.filter(m => alive(m) && !offIn(w, m)), here = live.filter(m => alive(m) === "work"); // at work in its own chat, without a call
  const both = work && [...new Set([work.receiver, ...here])];
  if (both?.length > 1) return {is: "work", by: both[0], text: `${list(both.map(m => called(w, m)))} are working`, word: "Working"};
  if (work) return {is: "work", by: work.receiver, text: `${called(w, work.receiver)} is working, ${minutes(work.answered)}`, word: "Working"};
  if (ring) return {is: "work", by: ring.receiver, text: ring.room ? "Waits until your PC has room" : ring.later ? "Goes on at " + clock(ring.later) : ring.queue ? `Waits until ${called(w, ring.receiver)} is free` : `Ringing ${called(w, ring.receiver)}`, word: ring.room ? "PC is full" : ring.later ? "Goes on at " + clock(ring.later) : "Ringing"};
  if (here.length) return {is: "work", by: here[0], text: `${list(here.map(m => called(w, m)))} ${here.length > 1 ? "are" : "is"} working`, word: "Working", alone: true};
  if (live.length) return {is: "work", by: live[0], text: `A program of ${called(w, live[0])} is running`, word: "Program runs", alone: true};
  if (hold) return {is: "rest", by: hold.receiver, text: `${called(w, hold.receiver)} is on hold since ${clock(hold.stopped)}`, word: "On hold"};
  if (w.board) return {is: "rest", text: BOARD[w.state]};
  const t = w.last || calls.at(-1)?.created;
  return {is: "rest", text: t ? "Last active " + clock(t) : "Resting"};
}
const pair = (w, s) => h("span", {class: `pair ${s.is}${s.is === "work" && s.by === w.members[0] ? " rev" : ""}`}, w.members.slice(0, 4).map((m, i) => [i ? h("span", {class: "wire"}) : null, badge(m)]), w.members.length > 4 && [h("span", {class: "wire"}), h("span", {class: "badge you", "aria-hidden": "true"}, "+" + (w.members.length - 4))]);

// ---- frame
const screens = {home: drawHome, today: drawToday, chats: drawChats, ais: drawAis, settings: drawSettings};
let waitingFrame = 0;
function draw() { // at most once for each picture on the screen
  if (waitingFrame) return;
  const mine = waitingFrame = requestAnimationFrame(drawNow);
  setTimeout(() => waitingFrame === mine && drawNow(), 80); // a covered window gets no pictures, but must still be right when you look again
}
function drawNow() {
  cancelAnimationFrame(waitingFrame); waitingFrame = 0;
  if (!state) return;
  sorted = new Map();
  const n = needs().length;
  $("need-count").hidden = !n; $("need-count").textContent = n;
  document.title = (n ? `(${n}) ` : "") + "RAABTA";
  if (wide.matches) drawSide();
  ui.project ? drawProject() : (screens[ui.tab])(); // only what can be seen
  if (ui.sheet) drawSheet();
}
function go(tab, project = "") {
  const from = ui.project, was = ui.tab;
  if (project !== from) { ui.facts = ui.each = false; ui.count = 40; ui.to = ""; $("tell-error").textContent = ""; if (project) { $("tell-text").value = drafts.get(project) || ""; } if (from) drafts.set(from, project ? "" : $("tell-text").value); }
  ui.tab = tab; ui.project = project; ui.sure = "";
  for (const s of document.querySelectorAll(".screen")) {
    const on = s.id === (project ? "project" : tab);
    s.classList.toggle("on", on); s.classList.toggle("fresh", on && s.id !== "project" && (was !== tab || (!!from && wide.matches))); s.classList.toggle("under", !!project && s.id === tab); s.inert = !on;
  }
  for (const b of $("tabs").children) b.dataset.v === tab && !(project && wide.matches) ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  $("app").classList.toggle("in-project", !!project);
  sessionStorage.setItem("tab", tab);
  drawNow();
  if (project && project !== from) $("project-body").scrollTop = find(project)?.board ? 0 : $("project-body").scrollHeight; // newest at the bottom, as in any chat
}
const drafts = new Map(), wide = matchMedia("(min-width: 760px)");
wide.onchange = () => go(ui.tab, ui.project);
function openProject(key) { // the phone's own back button brings you back
  if (key === ui.project) return;
  ui.project ? history.replaceState({project: key}, "") : history.pushState({project: key}, "");
  go(ui.tab, key);
}
function openSheet(on) {
  ui.sheet = on;
  $("app").classList.toggle("sheet-on", on); $("sheet").inert = !on; $("screens").inert = $("nav").inert = on;
  if (on) { drawNow(); setTimeout(() => ui.sheet && wide.matches && $("who").querySelector("button")?.focus({preventScroll: true}), 340); } // after it has arrived, so that it slides smoothly
}
addEventListener("popstate", e => {
  if (looking_at && !e.state?.view) return closeView();
  if (ui.sheet && !e.state?.sheet) openSheet(false);
  if ((e.state?.project || "") !== ui.project) go(ui.tab, e.state?.project || "");
});

// ---- home
function needs() { // everything that waits for the owner, oldest first
  const out = [...(state.unsure || []).map(u => ({key: "u" + u.id, unsure: u})), ...waiting().map(c => ({key: "c" + c.id, call: c}))]; // what you just wrote comes first
  for (const s of stuck()) out.push({key: "s" + s.id, stuck: s});
  for (const n of state.joins || []) out.push({key: "j" + n, join: n});
  for (const k of state.knocks || []) out.push({key: "k" + k.chat, knock: k});
  for (const w of state.works) { const empty = w.members.find(m => m.includes(":new-") && (w.waits || real(m) === "Antigravity")); if (empty && !state.calls.some(c => c.receiver === empty)) out.push({key: "n" + w.id, open: w, empty}); }
  for (const x of state.chatter || []) out.push({key: "h" + x.id, chatter: x});
  for (const p of state.projects) if (boardNeeds(p)) out.push({key: "p" + p.id, board: p});
  return out.filter(x => !gone.has(x.key));
}
function drawNotice() {
  const claude = state.agents.find(a => a.name === "claude" && a.status === "unplugged");
  const text = offline || (state.paused ? `Everything is paused${state.stopping?.length ? `. ${list([...new Set(state.stopping.map(app))])} ${new Set(state.stopping.map(app)).size > 1 ? "are" : "is"} still stopping` : ""}. Switch it off in Settings and they carry on.` : claude ? claude.new ? "Claude isn't connected yet. You can do that under AI apps." : "Claude isn't listening. Open it on your PC under AI apps." : state.full ? "Your PC is nearly full. Heavy jobs wait until it has room again. Everything else goes on." : "");
  const box = document.querySelector("#home .notice");
  box.hidden = !text; if (box.textContent !== text) box.textContent = text;
}
function drawHome() {
  $("desk").hidden = !state.unsure || !state.works.length; // an older RAABTA on the PC has no such box
  drawNotice();
  const all = needs(), n = all.length;
  $("home-title").textContent = state.early ? "Your projects" : !n ? "Nothing needs you" : n === 1 ? "One thing needs you" : n + " things need you";
  fill($("asks"), [morningCard(), updateCard(), ...all.map(x => card(x)), ...(state.away || []).map(awayCard)]);
  const rows = works().map(w => ({w, s: standing(w)})), row = ({w, s}) => h("li", {key: w.key}, h("button", {class: "row", do: "open", "data-v": w.key}, h("b", {}, w.name), pair(w, s), h("span", {class: "st"}, s.text)));
  const others = talks().map(w => ({w, s: standing(w)}));
  $("talks-title").hidden = !others.length;
  fill($("talks"), others.slice(0, ui.allTalks ? 99 : 4).map(row).concat(others.length > 4 && !ui.allTalks ? h("li", {key: "more"}, h("button", {class: "more", do: "all_talks"}, `Show ${others.length - 4} more`)) : []));
  fill($("projects"), rows.length ? rows.map(row)
    : [h("li", {class: "empty", key: "none"}, state.early ? "Waiting for your PC." : "No projects yet. Start one, and your AIs work on it together.")]);
}
function updateCard() { // a newer RAABTA is out
  const u = state.update?.new;
  if (!u || localStorage.getItem("later") === u.version) return null;
  return h("article", {class: "ask calm", key: "update"}, h("p", {class: "q"}, `RAABTA ${u.version} is out`), h("p", {}, "Get it on your PC and run the setup again. Your chats, projects and settings stay."), u.text && h("p", {class: "soft"}, u.text.length > 400 ? u.text.slice(0, 400) + "..." : u.text),
    h("p", {class: "error", role: "alert"}, errors.get("update") || ""), h("div", {class: "acts"}, act("Open the page", "go", "update_open", "", busy.has("update")), act("Later", "line", "update_later", u.version)));
}
function morningCard() { // what happened since yesterday evening
  const m = state.morning, many = (n, one, more) => n && `${n} ${n === 1 ? one : more}`;
  if (!m || gone.has("morning")) return null;
  const rows = m.rows.map(r => ({...r, w: find(r.key)})).filter(r => r.w);
  if (!rows.length) return null;
  return h("article", {class: "ask calm morning", key: "morning"}, h("p", {class: "q"}, "Since yesterday evening"),
    h("ul", {class: "rows"}, rows.slice(0, 6).map(r => h("li", {key: r.key}, h("button", {class: "row", do: "open", "data-v": r.key}, h("b", {}, r.w.name), h("span", {class: "soft"}, [many(r.done, "job finished", "jobs finished"), many(r.bad, "not done", "not done"), many(r.files, "file changed", "files changed")].filter(Boolean).join(", ")))))),
    m.planned > 0 && h("p", {class: "soft"}, `${many(m.planned, "call is", "calls are")} planned for today.`),
    h("div", {class: "acts"}, act("OK", "go", "morning_ok"), act("See all", "line", "morning_all")));
}
function drawSide() {
  const rows = works();
  fill($("side"), [h("p", {}, "Projects"), ...rows.map(w => h("button", {key: w.key, do: "open", "data-v": w.key, "aria-current": ui.project === w.key && "page"}, h("span", {}, w.name), h("span", {class: "dot " + standing(w).is}))),
    h("button", {key: "new", do: "new"}, icon("plus"), "New project")]);
}

// ---- today: what was finished, without the small talk
let today = null, todayFor = "", todayBusy = false, todayError = "";
async function loadToday() {
  const wish = ui.day + " " + new Date().toDateString() + " " + (state.calls || []).filter(c => c.finished).map(c => c.finished).reduce((a, b) => Math.max(a, b), 0); // asked again only when something was finished
  if (todayBusy || todayError || state.early || today && todayFor === wish) return;
  todayBusy = true;
  try { const d = await (line ? line.call("today", {back: ui.day}, false) : api("/app/today", {back: ui.day})); if (d.back === ui.day) { today = d; todayFor = wish; } }
  catch (e) { todayError = "This list can't be loaded right now."; setTimeout(() => { todayError = ""; draw(); }, 5000); }
  todayBusy = false;
  if (ui.tab === "today") draw();
}
const WEEKDAY = new Intl.DateTimeFormat("en", {weekday: "long"});
const dayName = n => n === 0 ? "Today" : n === 1 ? "Yesterday" : WEEKDAY.format(new Date(Date.now() - n * 86400000));
// Search in all old calls. The PC looks; only what was found is sent here.
let sought = {words: "", list: null, error: ""}, seekTimer = 0;
async function seek(words) {
  if (words.length < 2) return;
  try { const body = {words}, r = await (line ? line.call("search", body, false) : api("/app/search", body)); if (sought.words === words) sought = {words, list: r.found, error: ""}; }
  catch { if (sought.words === words) sought = {words, list: [], error: "The search didn't work right now. Try again in a moment."}; }
  draw();
}
$("seek").oninput = e => { const words = e.target.value.trim(); clearTimeout(seekTimer); sought = {words, list: null, error: ""}; ui.found = 0; drawNow(); seekTimer = setTimeout(() => seek(words), 400); };
const DATE = new Intl.DateTimeFormat(undefined, {day: "numeric", month: "short", hour: "numeric", minute: "2-digit"});
function drawFound() {
  const {list: got, error} = sought;
  $("today-sum").textContent = error || (sought.words.length < 2 ? "Type at least two letters." : !got ? "Searching" : !got.length ? "Nothing found. Try fewer or other words." : `${got.length}${got.length >= 20 ? " or more" : ""} found, best first.`);
  fill($("today-list"), !got?.length ? [] : [h("ul", {class: "day found", key: "found"}, got.map(c => { const wide = ui.found === c.id, w = works().find(w => w.id === c.work);
    return h("li", {key: c.id}, badge(c.sender === "owner" ? c.receiver : c.sender), h("div", {}, h("button", {class: "hit", do: "found", "data-v": c.id, "aria-expanded": String(wide)}, h("span", {class: "words"}, wide ? ownWords(c.message) : c.text)), wide && c.result && h("p", {class: "words"}, h("b", {}, "Answer: "), c.result),
      h("p", {class: "soft"}, `${c.sender === "owner" ? "You" : app(c.sender)} to ${c.receiver === "owner" ? "you" : app(c.receiver)}${w ? ", " + w.name : ""}, ${DATE.format(new Date(c.when * 1000))}`), wide && w && act("Open project", "plain", "open", w.key))); }))]);
}
function drawToday() {
  $("days").hidden = !!sought.words;
  if (sought.words) return drawFound();
  loadToday();
  const n = ui.day, d = today?.back === n ? today : null, done = d ? d.groups.reduce((s, g) => s + g.count, 0) : 0;
  $("today-title").textContent = dayName(n);
  fill($("days"), [0, 1, 2, 3, 4, 5, 6].map(i => h("button", {key: i, do: "day", "data-v": i, "aria-pressed": String(i === n)}, dayName(i))));
  const busy = n ? [] : [...works(), ...talks()].filter(w => standing(w).is === "work"), asks = n ? 0 : needs().length;
  $("today-sum").textContent = !d ? todayError || "Loading" : [`${done || "Nothing"} finished`, busy.length && `${busy.length} at work now`, asks && `${asks} ${asks > 1 ? "need" : "needs"} you`].filter(Boolean).join(", ") + ".";
  const groups = d ? [...d.groups] : [];
  for (const w of busy) if (d && !groups.some(g => g.key === w.key)) groups.push({key: w.key, count: 0, items: []});
  fill($("today-list"), groups.map(g => { const w = find(g.key); if (!w) return null; const s = standing(w), all = ui.dayWide.has(g.key), items = all ? g.items : g.items.slice(0, 3);
    return h("section", {class: "day", key: g.key}, h("button", {class: "dayhead", do: "open", "data-v": g.key}, h("b", {}, w.name), h("span", {class: "soft"}, g.count ? `${g.count} finished` : "")),
      !n && s.is !== "rest" && h("p", {class: "now " + s.is}, s.text),
      h("ul", {}, items.map(i => h("li", {key: i.id}, badge(i.who), h("div", {}, h("p", {class: "words"}, i.text), files(i.id, i.files), h("p", {class: i.bad ? "error" : "soft"}, `${app(i.who)}, ${TIME.format(new Date(i.at * 1000))}${i.bad ? ", not done" : ""}`))))),
      g.items.length > 3 && h("button", {class: "more", do: "today_all", "data-v": g.key}, all ? "Show less" : `Show ${g.items.length - 3} more`)); }));
}

// ---- pictures, videos and sounds the AIs made. The PC finds them in the messages and makes them small
const thumbs = new Map(), wanted = new Map(); // key -> address of the little picture, or false; and what is still to be asked for: key -> [call, tries]
let thumbing = false;
const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
const files = (call, list) => list?.length ? h("div", {class: "files", key: "files" + call}, list.map(f => {
  if (f.kind !== "sound" && !thumbs.has(f.key) && !wanted.has(f.key)) { wanted.set(f.key, [call, 0]); setTimeout(loadThumbs, 60); }
  const pic = thumbs.get(f.key);
  return h("button", {class: "file " + f.kind, key: f.key, do: "look", "data-v": JSON.stringify([call, f]), "aria-label": `Open ${f.name}`}, pic ? h("img", {src: pic, alt: ""}) : h("span", {class: "nopic"}, icon(f.kind === "video" ? "play" : f.kind)), pic && f.kind === "video" && h("span", {class: "play"}, icon("play")), h("span", {class: "fname"}, f.name));
})) : null;
const drawnFiles = list => (list || []).map(f => [f.key, thumbs.get(f.key)]);
async function loadThumbs() {
  if (thumbing || !wanted.size || document.hidden) return;
  thumbing = true;
  const some = [...wanted].slice(0, 8);
  try {
    const body = {files: some.map(([key, [call]]) => [call, key])}, got = await (line ? line.call("thumbs", body, false) : api("/app/thumbs", body));
    for (const [key, w] of some) {
      if (got[key]) thumbs.set(key, URL.createObjectURL(new Blob([bytes(got[key])], {type: "image/webp"})));
      else if (got[key] === false || ++w[1] > 80) thumbs.set(key, false); // a PC that is busy rendering needs minutes
      wanted.delete(key);
      if (!thumbs.has(key)) wanted.set(key, w); // still being made: to the end of the line
    }
    draw();
  } catch { for (const [key, w] of some) if (++w[1] > 5) { wanted.delete(key); thumbs.set(key, false); } }
  thumbing = false;
  if (wanted.size) setTimeout(loadThumbs, Math.min(8000, 2000 + 500 * Math.min(...[...wanted.values()].map(w => w[1]))));
}
let looking_at = null; // {call, file, stop, url}
const full = new Map(); // the last few opened files, so that opening one again is instant
async function look(call, file) {
  const me = looking_at = {call, file}, box = $("view-in"), note = $("view-note");
  $("view-name").textContent = file.name; note.textContent = "Getting it ready"; $("view-bar").hidden = true;
  const pic = thumbs.get(file.key); box.replaceChildren(...(pic ? [h("img", {src: pic, alt: file.name, class: "early"})] : []));
  $("app").classList.add("view-on"); $("viewer").inert = false; $("screens").inert = $("nav").inert = true; $("view-close").focus({preventScroll: true});
  try {
    let done = full.get(file.key);
    if (!done) {
      const parts = [], began = Date.now(); let type = "", count = 1, failed = 0;
      const got = (n, r, data) => { if (looking_at !== me || n !== parts.length) return; parts.push(data); count = r.parts; type = r.type; note.textContent = "Loading"; $("view-bar").hidden = count < 3; $("view-bar").value = parts.length / count; };
      while (parts.length < count) {
        const from = parts.length, body = {call, key: file.key, part: from}; let r;
        try { r = await (line ? line.call("file", {...body, count: 8}, false, p => got(p.part, p, p.bytes)) : api("/app/file", body)); }
        catch (e) { if (looking_at !== me) return; if (!/too many messages at once/.test(e.message) && !(/no answer|offline/.test(e.message) && ++failed < 4)) throw e; await new Promise(r => setTimeout(r, 4000)); continue; } // it goes on where it stopped
        if (looking_at !== me) return; // closed meanwhile
        if (r.wait) { const s = Math.round((Date.now() - began) / 1000); note.textContent = file.kind === "video" && s > 4 ? `Your PC makes a smaller video for your phone. ${s} seconds so far.` : "Getting it ready"; await new Promise(r => setTimeout(r, 2000)); if (looking_at !== me) return; continue; }
        if (r.data) got(from, r, bytes(r.data));
        if (parts.length > from) failed = 0; else if (++failed > 3) throw new Error("the file did not arrive; try again");
      }
      done = {type, url: URL.createObjectURL(new Blob(parts, {type}))};
      full.set(file.key, done);
      if (full.size > 4) { const [k, old] = full.entries().next().value; URL.revokeObjectURL(old.url); full.delete(k); }
    }
    $("view-bar").hidden = true; note.textContent = "";
    const e = file.kind === "image" ? h("img", {src: done.url, alt: file.name}) : h(file.kind === "video" ? "video" : "audio", {src: done.url, controls: true, playsinline: true, "aria-label": file.name});
    e.onerror = () => { note.textContent = "This device can't show it. Open it on your PC."; trouble(`${file.kind} ${done.type} error ${e.error?.code} ${e.error?.message || ""}`); };
    box.replaceChildren(e);
    if (file.kind !== "image") e.play().catch(() => {}); // some phones want one more tap
  } catch (e) { if (looking_at === me) { $("view-bar").hidden = true; note.textContent = say(e); trouble(`${file.kind} ${e.message}`); } }
}
const trouble = text => (line ? line.call("trouble", {text}, false) : api("/app/trouble", {text})).catch(() => {}); // a line in the PC's log, without the file's name
function closeView() {
  if (!looking_at) return;
  looking_at = null; $("view-in").replaceChildren(); $("app").classList.remove("view-on"); $("viewer").inert = true; $("screens").inert = $("nav").inert = ui.sheet;
}

// ---- which chat an app uses for a project
const pickChat = (w, m) => { const can = (state.chats || []).filter(c => c.agent === kin(m) && !w.members.includes(c.address)); return can.length ? h("div", {class: "hand", key: "pick" + m}, h("select", {"aria-label": crowd(w, m) ? `Instead of ${label(m)}` : `Chat in ${app(m)}`}, can.map(c => h("option", {value: c.address}, c.title + (c.project && c.project !== "Outside of Project" && c.project !== c.title ? ` (${c.project})` : "")))), act("Use this chat", "line", "seat", w.id + " " + m, busy.has("n" + w.id + " " + m))) : null; };

// ---- cards: what needs you
const act = (text, cls, does, v, off) => h("button", {class: cls, do: does, "data-v": v, disabled: !!off}, text);
const silence = c => c.why === "usage" ? `${app(c.receiver)}'s usage has run out${c.until ? " until " + clock(c.until) : ""}.` : c.why === "error" ? `${app(c.receiver)} stopped because of an error.` : c.why === "line" ? `${app(c.receiver)} isn't connected.` : c.answered ? `${app(c.receiver)} went quiet in the middle of its work.` : `${app(c.receiver)} didn't answer.`;
function card(x) {
  const k = x.key, error = h("p", {class: "error", role: "alert"}, errors.get(k) || ""), off = busy.has(k);
  const make = (who, name, q, more, ...buttons) => h("article", {class: "ask", key: k}, h("div", {class: "who"}, badge(who), h("span", {}, name && h("b", {}, name), name && ", ", app(who))), h("p", {class: "q words"}, q), more && h("p", {class: "words"}, more), x.call && files(x.call.id, x.call.files?.filter(f => f.where === "message")), h("div", {class: "acts"}, buttons), error);
  if (x.join) return make(x.join, "", `${app(x.join)} wants to join`, "It will see your chats' names, ring them, and take tasks. It can't approve anything for you. Only let it in if you just added it.", act("Let it in", "go", "join", x.join, off), act("No", "line", "join_no", x.join, off));
  if (x.chatter) { const t = x.chatter, w = state.works.find(w => w.id === t.work); return make(t.a, w ? w.name : "", `${app(t.a)} and ${app(t.b)} rang each other ${t.n} times in an hour`, "That's unusually often, and it uses up your allowance. It can be fine when they have a lot to do together.", act("It's fine", "go", "fine", t.id, off), w && act("Stop the project", "line", "chat_stop", t.id, off)); }
  if (x.stuck) { const s = x.stuck; return make(s.chat, works().find(w => w.members.includes(s.chat))?.name || "", `${app(s.chat)} waits for you to press Allow`, `It wants to: ${s.what}\n\nAnswer it on your PC, in the chat "${s.title}". This card then goes away by itself.`, act("OK, I'll do it there", "line", "seen", x.key)); }
  if (x.unsure) { const u = x.unsure, all = ui.wide === u.id, seen = all ? u.works : u.works.slice(0, 4); return h("article", {class: "ask", key: k}, h("p", {class: "q"}, "Which project is this for?"), h("p", {}, u.text), h("div", {class: "acts"}, seen.map((w, i) => act(works().find(p => p.id === w)?.name || "Project", i ? "line" : "go", "desk_to", u.id + " " + w, off)),
    seen.length < u.works.length && act("More", "plain", "desk_all", u.id), act("Don't send it", "plain", "desk_drop", u.id, off)), error); }
  if (x.knock) { const n = x.knock; return make(n.chat, n.project === "Outside of Project" ? "" : n.project, `Let "${n.title}" work with your other AIs?`, `${n.out ? "It wants to ring " + n.other : n.other + " wants to ring it"}${n.more ? `, and ${n.more} more ${n.more > 1 ? "calls wait" : "call waits"}` : ""}:\n${n.text}`, act("Let it in", "go", "chat_in", n.chat, off), act("No", "line", "chat_no", n.chat, off)); }
  if (x.open) return make(x.empty, x.open.name, `${app(x.empty)} has no chat for this folder yet`, `On your PC, open the folder ${windows(x.open.folder)} in ${real(x.empty)} and send any first message in a new chat. ${x.open.waits ? "The project then starts" : "It then joins"} by itself.\n\nIs the chat already there? Choose it here:`, pickChat(x.open, x.empty) || act("Open project", "line", "open", "w" + x.open.id));
  if (x.board) { const p = x.board; return make(p.lead, p.name, p.state === "asking" ? "The task list is ready. Is it OK?" : p.lead_late ? `${label(p.lead)} hasn't started` : "A task needs you", "", act("Look at it", "go", "open", "b" + p.id)); }
  const c = x.call, w = works().find(w => inside(w, c)), name = w ? w.name : c.sender === "owner" ? "" : title(c.sender);
  if (c.receiver === "owner") {
    const a = c.asked, [q, ...more] = a ? c.message.split("\n\n") : [c.message]; // asked in its own chat, with the buttons it has there
    if (a?.there === "typed") return make(c.sender, name, q, `${more.length ? more.join("\n\n") + "\n\n" : ""}${app(c.sender)} can't do this step with a button here. ${a.other ? `${app(a.other)} can do it instead, or you type` : "Type"} yes in the chat "${title(c.sender)}" on your PC.`,
      a.other && act(`Let ${app(a.other)} do it`, "go", "give", c.id), act("Not now", "line", "cancel", c.id));
    if (a?.there) return make(c.sender, name, q, "It waits for your choice in its chat on your PC.", act("OK, I'll do it there", "line", "cancel", c.id));
    const e = make(c.sender, name, q, more.join("\n\n"), ui.write === c.id ? [] : a?.choices.length ? [...a.choices.map((x, i) => act(x, i ? "line" : "go", "choose", c.id + " " + i)), act("Write", "line", "write", c.id), act("Already answered", "plain", "cancel", c.id)] : [act("Yes", "go", "yes", c.id), act("No", "line", "no", c.id), act("Write", "line", "write", c.id), act("Already answered", "plain", "cancel", c.id)]);
    if (ui.write === c.id) e.lastChild.before(h("div", {class: "write", key: "write"}, h("textarea", {rows: 2, id: "answer", "aria-label": "Your answer", placeholder: "Your answer"}),
      h("div", {class: "acts"}, act("Send", "go", "reply", c.id), act("Back", "line", "write", 0))));
    return e;
  }
  if (c.silent) return make(c.receiver, name, silence(c), [c.why === "usage" && c.until && "It then goes on by itself.", c.why === "line" && "It goes on by itself when the app is connected again.", c.helper && `${app(c.helper)} can do its part, and may then change its files too.`].filter(Boolean).join(" "),
    c.helper && act("Give it to " + app(c.helper), "go", "take_over", c.id), act("Try again", c.helper ? "line" : "go", "approve", c.id), act("Cancel", "line", "cancel", c.id));
  if (c.receiver.includes(":new-")) return make(c.receiver, name || (c.note || "").replace("new chat for ", ""), `Confirm the new ${real(c.receiver)} chat`, `In the ${real(c.receiver)} window on your PC, confirm the folder and press send.`,
    act("Open it again", "go", "reopen", c.id, off), act("Cancel", "line", "cancel", c.id));
  return make(c.sender, name, `${app(c.sender)} wants to ring ${label(c.receiver)}`, `Stopped because ${c.note}.\n\n${c.message.slice(0, 400)}`, act("Let it through", "go", "approve", c.id), act("Cancel", "line", "cancel", c.id));
}
const awayCard = a => h("article", {class: "ask calm", key: "a" + a.away}, h("div", {class: "who"}, badge(a.by), h("span", {}, h("b", {}, app(a.by)), " stands in for " + app(a.away))),
  h("p", {}, `It does the work of ${label(a.away)} since ${clock(a.since)}. When ${app(a.away)} has usage again, tap the button: it hears what was done and carries on.`),
  h("div", {class: "acts"}, act(app(a.away) + " is back", "go", "back_again", a.away, busy.has("a" + a.away))), h("p", {class: "error", role: "alert"}, errors.get("a" + a.away) || ""));

// Shows the result at once, and puts the card back if the PC refuses.
async function quick(key, path, body, done) {
  errors.delete(key); gone.add(key);
  for (const e of document.querySelectorAll(`[data-key="${CSS.escape(key)}"].ask`)) leave(e);
  toast(done); draw();
  try {
    const r = await api("/app/" + path, body);
    if (r.queued) toast("Saved. It is sent when your PC is back online");
    if (key[0] !== "c") setTimeout(() => { gone.delete(key); draw(); }, 4000);
    refresh();
  } catch (e) { gone.delete(key); errors.set(key, say(e)); toast("That didn't work"); draw(); }
}
// For what takes a moment on the PC: the button waits, and the error shows beside it.
async function slow(key, path, body, done) {
  if (busy.has(key)) return;
  busy.add(key); errors.delete(key); draw();
  try {
    const r = await api("/app/" + path, body);
    toast(r.hidden ? HIDDEN : r.queued ? "Saved. It is sent when your PC is back online" : done);
    await refresh();
    return r;
  } catch (e) { errors.set(key, say(e)); }
  finally { busy.delete(key); draw(); }
}

// ---- one project
const flips = new Map(); // a switch moves at once; the PC follows
const switched = w => flips.get(w.key) ?? !!w.auto;
const TASK = {waiting: "Waiting", working: "Working", done: "Done", stuck: "Stuck", skipped: "Skipped", cancelled: "Cancelled"};
const BOARD = {planning: "The lead is writing the task list", draft: "No task list yet", asking: "Waiting for your OK", running: "Running", paused: "Paused", checking: "The lead is checking the work", done: "Finished"};
const offIn = (w, m) => flips.has(w.key + " " + m) ? !flips.get(w.key + " " + m) : !!w.off?.includes(m); // an AI you switched off for one project
const switchedOff = c => state.works.some(w => w.members.includes(c.receiver) && offIn({...w, key: "w" + w.id}, c.receiver));
const halted = (w, s) => { const all = a => [...new Set(a.map(n => called(w, n)))], names = a => list(all(a)); return s.waits.length ? `${names(s.waits)} ${all(s.waits).length > 1 ? "are" : "is"} stopping` : s.failed.length ? `Stopped, but ${names(s.failed)} didn't confirm` : "Stopped since " + clock(s.at); };
function drawProject() {
  const w = find(ui.project), body = $("project-body"), low = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
  if (!w) {
    fill($("project-head"), [h("div", {class: "title"}, h("button", {class: "back", do: "back", "aria-label": "Back"}, icon("back")), h("h1", {}, starting === ui.project ? "Starting" : "Project"))]);
    fill($("project-top"), [h("p", {class: "empty"}, starting === ui.project ? "Your project is being started." : "This project is no longer on the list.")]);
    fill($("talk"), []); fill($("project-asks"), []); $("tell").hidden = true;
    return;
  }
  const calls = callsOf(w), asks = needs(), here = asks.filter(x => x.stuck ? w.members.includes(x.stuck.chat) : x.call && (w.other ? calls.includes(x.call) : inside(w, x.call))), elsewhere = asks.length - here.length;
  const s = standing(w), real = w.members.filter(m => !m.includes(":new-") && !offIn(w, m));
  fill($("project-head"), [
    h("div", {class: "title"}, h("button", {class: "back", do: "back", "aria-label": elsewhere ? `Back. ${elsewhere} more ${elsewhere > 1 ? "need" : "needs"} you` : "Back"}, icon("back"), elsewhere > 0 && h("span", {class: "count"}, String(elsewhere))), h("h1", {}, w.name), !w.other && !w.board && !w.stopped && !state.paused && real.length && h("button", {class: "line danger halt", do: "halt", "data-v": w.key, disabled: busy.has("h" + w.key), "aria-label": "Stop everyone in this project"}, "Stop"), !w.other && h("button", {class: "plain", do: "facts", "aria-expanded": String(ui.facts), "aria-label": "About this project"}, icon("info"))),
    h("div", {class: "line-up"}, w.members.length > 1 && pair(w, s), h("div", {class: "names"}, w.members.slice(0, 4).map(m => h("div", {}, h("b", {}, crowd(w, m) && !m.includes(":new-") ? label(m) : app(m)), h("span", {}, m.includes(":new-") ? "No chat yet" : offIn(w, m) ? w.going?.includes(m) ? "Stopping" : "Off" : s.by === m ? s.word : !state.paused && w.stopped ? w.stopped.waits.includes(m) ? "Stopping" : "Stopped" : !state.paused && calls.some(c => c.receiver === m && c.state === "answered" && !c.stopped) ? calls.some(c => c.receiver === m && c.unread) ? "Not started" : "Working" : alive(m) ? alive(m) === "work" ? "Working" : "Program runs" : s.alone ? "Resting" : s.is === "rest" ? !s.by && s.word || "Resting" : "Waiting"))), w.members.length > 4 && h("div", {}, h("b", {}, `${w.members.length - 4} more`), h("span", {}, "Each AI")))),
    w.stopped && h("div", {class: "item", key: "stopped"}, h("div", {}, h("b", {}, halted(w, w.stopped)), h("p", {class: errors.has("h" + w.key) ? "error" : "soft"}, errors.get("h" + w.key) || "Nothing is lost. They carry on where they left off.")), act("Continue", "go", "carry_on", w.key, busy.has("h" + w.key))),
    !w.stopped && errors.has("h" + w.key) && h("p", {class: "error", role: "alert", key: "halt-error"}, errors.get("h" + w.key)),
    !w.other && h("div", {class: "chips views", key: "views", role: "group", "aria-label": "What to show"}, [["", "Talk"], ["1", w.members.length > 1 ? "Each AI" : "What it does"], ...(w.board ? [] : [["2", "Planned"], ["3", "Note"], ["4", "Changes"]])].map(([v, t]) => h("button", {key: "v" + v, do: "each", "data-v": v, "aria-pressed": String(ui.each === (PAGES[v] || !!v))}, t)))]);
  $("each").hidden = !ui.each; $("project-top").hidden = $("talk").hidden = !!ui.each;
  if (ui.each === "plans") drawPlans(w); else if (ui.each === "note") drawNote(w); else if (ui.each === "changes") drawChanges(w); else if (ui.each) { drawEach(w, calls); watch(); } else fill($("each"), []);
  const facts = ui.facts && !w.other && h("div", {class: "facts", key: "facts"}, w.folder && h("p", {class: "soft words"}, windows(w.folder)), !w.board && h("p", {class: "soft"}, `${w.used} ${state.per_hour ? `of ${state.per_hour} calls used` : w.used === 1 ? "call" : "calls"} this hour`),
    w.members.map(m => [h("p", {class: "soft words"}, `${app(m)}: ${m.includes(":new-") ? "no chat yet" : label(m)}`), !w.board && !own(m.split(":")[0]) && pickChat(w, m)]), !w.board && h("div", {class: "acts"}, act("Add or take out an AI or chat", "line", "people", w.key)),
    ui.sure === w.key ? h("div", {class: "item"}, h("div", {}, h("b", {}, w.board ? "Stop this project?" : "Remove it from the list?"), h("p", {}, w.board ? "Tasks that haven't started are cancelled. Chats and files stay." : "Chats and files stay. It comes back if they ring each other again.")), act(w.board ? "Stop" : "Remove", "line danger", "drop", w.key, busy.has("d" + w.key)), act("Keep", "plain", "sure", ""))
      : h("div", {class: "acts"}, act(w.board ? "Stop project" : "Remove project", "line", "sure", w.key)), h("p", {class: "error", role: "alert"}, errors.get("d" + w.key) || ""));
  fill($("project-top"), [facts, w.board && drawBoard(w), w.waits && h("div", {class: "facts", key: "waits"}, h("b", {}, "What you asked for"), h("p", {class: "words"}, w.waits))]);
  talk(calls);
  if (!calls.length && !w.board && !w.waits && !$("talk").children.length) fill($("talk"), [h("li", {class: "empty", key: "none"}, real.length > 1 ? "Nothing said yet. Tell them what to do below." : "Nothing said yet. Write to it below, and its answer comes here.")]);
  fill($("project-asks"), here.map(card));
  $("tell").hidden = !real.length || typeof ui.each === "string"; $("tell-text").placeholder = real.length === 1 ? "Write to " + called(w, real[0]) : "Tell them something";
  if (ui.to !== "all" && !real.includes(ui.to)) ui.to = real.length === 1 ? real[0] : "all";
  fill($("to"), real.length > 1 ? [["all", real.length === 2 ? "Both" : "All"], ...real.map(m => [m, called(w, m)])].map(([v, t]) => h("button", {key: v, do: "to", "data-v": v, "aria-pressed": String(ui.to === v)}, t)) : []);
  $("to").hidden = real.length < 2;
  if (low && !w.board && !ui.each) body.scrollTop = body.scrollHeight; // stay at the newest, unless you scrolled up to read
}

// ---- what each AI of a project is doing, read from its own chat on the PC
let seen = {}, seenAt = 0, seenBusy = false, seenError = "";
async function watch() { // only while you look at it
  const w = ui.each === true && find(ui.project);
  if (!w || seenBusy || document.hidden || offline || state.early || Date.now() - seenAt < 3500) return;
  seenBusy = true;
  try { const b = {chats: w.members.filter(m => !m.includes(":new-"))}, r = await (line ? line.call("watch", b, false) : api("/app/watch", b)); seen = {...seen, ...r.seen}; seenError = ""; }
  catch { seenError = "This can't be loaded right now. Trying again."; }
  seenBusy = false; seenAt = Date.now();
  if (ui.each) draw();
}
setInterval(() => ui.each && ui.project && watch(), 4000);
function drawEach(w, calls) {
  const on = w.members.filter(m => !offIn(w, m)).length;
  const auto = !w.other && !w.board && w.members.length > 1 && h("div", {class: "item together", key: "auto"}, h("div", {}, h("b", {id: "auto-now"}, "Work together by themselves"), h("p", {class: errors.has("s" + w.key) ? "error" : "soft"}, errors.get("s" + w.key) || (switched(w) ? "They share the work without you asking" : "Now they do it only when you ask or it's needed"))),
    h("button", {class: "switch", role: "switch", do: "auto", "data-v": w.key, "aria-checked": String(switched(w)), "aria-labelledby": "auto-now"}));
  fill($("each"), [auto, seenError && h("p", {class: "error", key: "each-error", role: "alert"}, seenError), ...w.members.map(m => {
    const a = kin(m), k = w.key + " " + m, name = called(w, m), off = offIn(w, m), live = seen[m], leads = on > 1 && w.lead === m, none = m.includes(":new-"), all = ui.eachWide.has(m);
    const mine = calls.filter(c => c.receiver === m && c.kind !== "stop"), now = mine.filter(c => c.state === "answered" && !c.stopped).at(-1), asks = calls.find(c => c.sender === m && c.receiver === "owner" && c.state === "waiting_for_owner" && !gone.has("c" + c.id));
    const works = live?.works && !off, recent = live ? [...live.steps].reverse() : mine.filter(c => c.result && c.result !== "picked up").slice(-14).reverse().map(c => [c.finished || c.created, c.result, true]); // newest first: that is what you look for
    const text = none ? "No chat yet" : off ? w.going?.includes(m) ? "Stopping" : "Off in this project" : state.paused ? "Paused" : w.stopped ? w.stopped.waits.includes(m) ? "Stopping" : "Stopped" : asks ? "Waits for your answer" : now ? now.unread ? "Hasn't started yet" : "Working, " + minutes(now.answered) : works ? "Working in its own chat" : live === undefined && !seenError ? "Looking" : live?.at ? "Resting since " + clock(live.at) : "Resting";
    return h("section", {class: "each" + (off ? " off" : ""), key: "e" + m, "aria-label": name},
      h("div", {class: "item"}, badge(m), h("div", {}, h("b", {id: "is-" + m}, crowd(w, m) ? `${app(m)}: ${label(m)}` : name), h("p", {class: errors.has(k) ? "error" : "soft"}, errors.get(k) || (leads && !off ? "Leads. " : "") + text)),
        !w.board && w.members.length > 1 && !none && h("button", {class: "switch", role: "switch", do: "ai", "data-v": k, "aria-checked": String(!off), "aria-labelledby": "is-" + m, disabled: !off && on < 2, title: !off && on < 2 && "One AI has to stay on"})),
      off && h("p", {class: "soft"}, "It gets no work from this project, and the others can't ring it."),
      now && !off && h("div", {class: "doing"}, h("p", {class: "soft"}, `Asked by ${now.sender === "owner" ? "you" : called(w, now.sender)}`), h("p", {class: "words clip"}, ownWords(now.message).slice(0, 600)), now.note && now.note !== "started" && [h("p", {class: "soft"}, "Its last note"), h("p", {class: "words"}, now.note)]),
      works && live.plan.length > 0 && h("ol", {class: "plan"}, live.plan.map((p, i) => h("li", {key: "p" + i, class: p.state}, h("span", {class: "tick"}, icon("tick")), h("span", {}, p.text), h("span", {class: "soft"}, p.state === "completed" ? "Done" : p.state === "in_progress" ? "Now" : "")))),
      recent.length > 0 && h("ul", {class: "steps"}, recent.slice(0, all ? 14 : 4).map(([t, words, said]) => h("li", {key: "s" + t + words.slice(0, 20), class: said && "said"}, h("time", {class: "soft"}, clock(t)), h("p", {class: "words" + (all ? "" : " clip")}, words)))),
      h("div", {class: "acts"}, recent.length > 4 && h("button", {class: "more", do: "each_all", "data-v": m}, all ? "Show less" : "Show more"),
        !w.board && on > 1 && !off && !leads && !none && h("button", {class: "more", do: "lead_on", "data-v": w.key + " " + m, disabled: busy.has(k)}, "Let it lead"),
        !w.board && w.members.length > 1 && ui.sure !== "out " + k && h("button", {class: "more", do: "sure", "data-v": "out " + k, disabled: busy.has(k)}, "Take it out")),
      ui.sure === "out " + k && h("div", {class: "item out"}, h("div", {}, h("b", {}, `Take ${name} out of this project?`), h("p", {}, "It stops working on it, and the others can't ring it any more. Its chat and files stay.")), act("Take out", "line danger", "leave", k, busy.has(k)), act("Keep", "plain", "sure", "")),
      !none && live === null && h("p", {class: "soft"}, own(a) ? `${app(m)} runs on its own computer, so only its calls and notes can be shown here.` : `${app(m)}'s own chat can't be read right now, so only its calls are shown here.`),
      live && !recent.length && h("p", {class: "soft"}, "It hasn't done anything lately."));
  }), !w.board && drawJoin(w)]);
  for (const s of $("each").querySelectorAll("select[data-now]")) if (s.value !== s.dataset.now) s.value = s.dataset.now;
}
const PAGES = {2: "plans", 3: "note", 4: "changes"};
// ---- what every AI of the project should know
const noteDraft = new Map(); // key -> {text, was}: what you typed and have not saved, and which note it started from
function drawNote(w) {
  const d = noteDraft.get(w.key), k = "note" + w.key, dirty = d && d.text !== w.note;
  fill($("each"), [h("section", {class: "each join", key: "note"},
    h("label", {}, "Every AI of this project reads this with its calls, so you don't have to say it again. Passwords don't belong here.",
      h("textarea", {id: "note-text", rows: 9, maxlength: 1500, placeholder: "Prices are in euros.\nThe boss decides who may see the budget.\nAsk before changing the colours."})),
    h("p", {class: "error", role: "alert"}, errors.get(k) || ""),
    h("div", {class: "acts"}, act(busy.has(k) ? "Saving" : dirty || !w.note ? "Save" : "Saved", "go", "note_save", w.key, busy.has(k) || !dirty), dirty && act("Undo", "plain", "note_undo", w.key)))]);
  const box = $("note-text"), text = d ? d.text : w.note;
  if (box.value !== text) box.value = text;
}
// ---- which files changed, seen by the PC in the project's folder
let changed = null, changedAt = 0, changedBusy = false, changedError = "";
async function loadChanges(w) {
  if (changedBusy || document.hidden || offline || state.early || changed?.key === w.key && Date.now() - changedAt < 20000) return;
  changedBusy = true;
  try { const r = await (line ? line.call("changes", {id: w.id}, false) : api("/app/changes", {id: w.id})); changed = {...r, key: w.key}; changedError = ""; }
  catch { changedError = "This can't be loaded right now. Trying again."; }
  changedBusy = false; changedAt = Date.now();
  if (ui.each === "changes") draw();
}
setInterval(() => { const w = ui.each === "changes" && ui.project && find(ui.project); if (w) loadChanges(w); }, 5000);
function drawChanges(w) {
  if (w.folder) loadChanges(w);
  const c = changed?.key === w.key ? changed : null, days = new Map();
  for (const f of c?.files || []) { const d = dateOf(f.at * 1000); days.has(d) ? days.get(d).push(f) : days.set(d, [f]); }
  const none = !w.folder ? "This project has no folder, so its changes can't be listed." : c?.big ? "This folder has too many files to watch." : c && !c.files.length ? "No files have changed in the last 7 days. From now on, what your AIs change in this folder is listed here." : !c ? changedError || "Loading" : "";
  fill($("each"), [none && h("p", {class: "soft none", key: "none"}, none), ...[...days].map(([d, files], i) => { const wide = ui.wide.has("f" + d), n = Math.round((new Date(dateOf(Date.now())) - new Date(d)) / 864e5);
    return h("section", {class: "each", key: "f" + d}, h("b", {}, `${dayName(n)}: ${files.length}${c.more && i === days.size - 1 ? " or more" : ""} ${files.length === 1 ? "file" : "files"}`),
      h("ul", {class: "changed"}, files.slice(0, wide ? 200 : 8).map(f => { const at = f.path.lastIndexOf("/"); return h("li", {key: f.path}, h("span", {class: "words"}, f.path.slice(at + 1), at > 0 && h("small", {class: "soft"}, f.path.slice(0, at))), h("span", {class: "soft"}, [KIND[f.kind], f.who && app(f.who), TIME.format(new Date(f.at * 1000))].filter(Boolean).join(", "))); })),
      files.length > 8 && h("button", {class: "more", do: "changed_all", "data-v": "f" + d}, wide ? "Show less" : `Show ${files.length - 8} more`)); })]);
}
const KIND = {new: "New", changed: "", gone: "Deleted"};
// ---- calls at a set time
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const dateOf = t => { const d = new Date(t); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
function drawPlans(w) {
  const mine = (state.plans || []).filter(p => p.work === w.id), f = ui.plan?.key === w.key ? ui.plan : null, k = "plan" + w.key, real = w.members.filter(m => !m.includes(":new-"));
  const pick = (id, now, list) => h("select", {id: "plan-" + id, "data-now": now}, list.map(([v, t]) => h("option", {value: v, selected: v === now}, t)));
  const form = f && h("section", {class: "each join", key: "plan-form", "aria-label": "Plan a call"}, h("b", {}, "Plan a call"),
    real.length > 1 && h("div", {class: "tiles", role: "group", "aria-label": "Who"}, real.map(m => h("button", {key: m, do: "plan_who", "data-v": m, "aria-pressed": String(m === f.who)}, badge(m), crowd(w, m) ? label(m) : app(m)))),
    h("label", {key: "text"}, "What should it do?", h("textarea", {id: "plan-text", rows: 3, maxlength: 4000, placeholder: f.only === "news" ? "See how it goes, and tell me what I have to know" : f.only ? "Find out why, and repair it" : "Check yesterday's sales and tell me in two sentences"})),
    h("label", {key: "only"}, "Ring it", pick("only", f.only, [["", "Every time"], ["news", "Only when something changed"], ["site", "Only when a website doesn't work"]])),
    f.only === "news" && h("p", {class: "soft", key: "news"}, "Your PC looks whether files changed or calls ended in this project. If not, nobody is rung. If the AI finds nothing for you, your phone stays silent."),
    f.only === "site" && h("label", {key: "url"}, "Address of the website", h("input", {id: "plan-url", type: "url", inputmode: "url", autocomplete: "off", placeholder: "https://example.com"}), h("span", {class: "soft"}, "Your PC looks by itself. That uses none of your allowance.")),
    h("label", {key: "every"}, f.only ? "How often to look" : "When", pick("every", f.every, [...(f.only === "site" ? [["15", "Every 15 minutes"], ["60", "Every hour"]] : f.only ? [["60", "Every hour"], ["240", "Every 4 hours"]] : []), ["day", "Every day"], ["weekdays", "Monday to Friday"], ["week", "Every week"], ["once", "Once"]])),
    f.every === "week" && h("label", {key: "day"}, "Day", pick("day", f.day, DAYS.map((d, i) => [String(i), d]))),
    f.every === "once" && h("label", {key: "date"}, "Date", h("input", {id: "plan-date", type: "date", value: f.date, min: dateOf(Date.now())})),
    !+f.every && h("label", {key: "at"}, "Time", h("input", {id: "plan-at", type: "time", value: f.at})),
    h("p", {class: "error", role: "alert"}, errors.get(k) || ""),
    h("div", {class: "acts"}, act(busy.has(k) ? "Saving" : "Save", "go", "plan_save", w.key, busy.has(k)), act("Cancel", "plain", "plan_open", "")));
  fill($("each"), [...mine.map(p => h("section", {class: "each", key: "p" + p.id},
    h("div", {class: "item"}, badge(p.who), h("div", {}, h("b", {}, p.says), h("p", {class: "soft"}, `${crowd(w, p.who) ? called(w, p.who) + ". " : ""}${p.check ? "Looks" : "Rings"} next on ${DATE.format(new Date(p.next * 1000))}${p.by === "owner" ? "" : `. Planned by ${app(p.by)}`}`))),
    h("p", {class: "words"}, p.text), p.check && h("p", {class: "soft words"}, p.check), p.trouble && h("p", {class: "error words"}, `Right now: ${p.trouble}`), h("p", {class: "error", role: "alert"}, errors.get("p" + p.id) || ""),
    h("div", {class: "acts"}, h("button", {class: "more", do: "plan_drop", "data-v": p.id, disabled: busy.has("p" + p.id)}, "Take it off")))),
    !mine.length && !f && h("p", {class: "soft none", key: "none"}, "Nothing is planned. You can have an AI rung at a set time, for example every morning at nine."),
    form || h("div", {class: "each acts", key: "plan-add"}, h("button", {class: "line", do: "plan_open", "data-v": w.key}, "Plan a call"))]);
  for (const s of $("each").querySelectorAll("select[data-now]")) if (s.value !== s.dataset.now) s.value = s.dataset.now;
}
function drawJoin(w) { // one more AI for this project
  const can = appsNow().map(a => a.name).filter(a => !own(a) || !w.members.includes(a)), f = ui.join, k = "add" + w.key;
  if (!can.length) return null;
  if (!f || f.key !== w.key || !can.includes(f.app)) return h("div", {class: "each acts", key: "join"}, h("button", {class: "line", do: "join_open", "data-v": w.key}, "Add an AI or chat"));
  const at = f.chat ?? joinChat(w, f.app), fresh = at.endsWith(":new"), mine = l => (l || []).filter(c => c.agent === f.app && !w.members.includes(c.address)), long = c => c.title + (c.project && c.project !== "Outside of Project" && c.project !== c.title ? ` (${c.project})` : "");
  const lead = w.members.find(m => m === w.lead) || w.members[0], pick = (id, now, list) => h("select", {id, "data-now": now}, list.map(([v, t]) => h("option", {value: v, selected: v === now}, t)));
  return h("section", {class: "each join", key: "join", "aria-label": "Add an AI or chat"}, h("b", {}, "Add an AI or chat"),
    h("div", {class: "tiles", role: "group", "aria-label": "AI apps"}, can.map(a => h("button", {key: a, do: "join_app", "data-v": a, "aria-pressed": String(a === f.app)}, badge(a), both(a)))),
    !own(f.app) && h("label", {key: "chat " + f.app}, "Chat in " + real(f.app), pick("join-chat", at, [["", "Choose a chat"], [f.app + ":new", "New chat"], ...mine(state.chats).map(c => [c.address, long(c)]), ...mine(state.blocked).map(c => [c.address, long(c) + ", kept out until now"])]),
      fresh && h("span", {class: "soft"}, f.app === "claude" ? "It opens on your PC. You confirm it there once." : "You open the folder there once; the app tells you when.")),
    fresh && !w.folder && h("label", {key: "folder"}, "Folder for the new chat", pick("join-folder", f.folder || "", [["", "Choose a folder"], ...state.folders.map(x => [x.path, last(x.path)])])),
    h("label", {key: "text"}, "What should it do?", h("textarea", {id: "join-text", rows: 2, maxlength: 6000, placeholder: `Leave it empty, and it asks ${called(w, lead)} for its share`})),
    h("p", {class: "error", role: "alert"}, errors.get(k) || ""),
    h("div", {class: "acts"}, act(busy.has(k) ? "Adding" : "Add " + app(f.app), "go", "join_go", w.key, busy.has(k)), act("Cancel", "plain", "join_open", "")));
}
const joinChat = (w, a) => own(a) ? a : w.members.some(m => kin(m) === a) ? "" : w.folder ? (state.folders.find(f => f.path.toLowerCase() === w.folder.toLowerCase())?.chats || []).find(c => c.startsWith(a + ":")) || a + ":new" : ""; // the chat it already has in the project's folder
function talk(calls) { // calls read as one conversation
  const out = [], sent = new Map(), w = find(ui.project), by = m => `${m.who === "owner" ? "You" : called(w, m.who)}${m.to ? " to " + list(m.to.map(n => n === "owner" ? "you" : called(w, n))) : ""}`; // what you wrote to several at once is one message
  for (const c of calls) {
    const all = c.also && [c.message, ...[c.receiver, ...c.also].sort()].join("\n"), first = all && sent.get(all);
    if (first && c.created - first.at < 5) { first.to.push(c.receiver); first.calls.push(c); }
    else if (c.kind !== "callback" && !(c.receiver === "owner" && c.state === "waiting_for_owner")) out.push({key: "m" + c.id, who: c.sender, to: [c.receiver], at: c.created, text: ownWords(c.message), from: c, calls: [c]});
    if (all && !(first && c.created - first.at < 5)) sent.set(all, out.at(-1));
    if (c.result && c.result !== "picked up") {
      const told = c.receiver === "owner" && /^answered in the chat(?:: ([^]*))?$/.exec(c.result), quiet = c.state === "failed" && c.result.includes("was not heard from for"), back = c.kind === "callback";
      out.push({key: "r" + c.id, who: c.receiver, to: c.sender === "owner" ? null : [c.sender], at: c.finished || c.created, from: c, quiet, bad: c.state !== "done" && !told, about: back ? c.message.split("\n\nResult: ").slice(1).join(" ") : ownWords(c.message),
        text: told ? (told[1] || `You answered this in ${called(w, c.sender)}'s own chat.`) : quiet ? "No word came back. The work may still be done." : c.result, small: back && c.state === "done" && c.result.length <= 120 && !(c.files || []).some(f => f.where === "result")});
    }
    else if (c.state === "answered" && c.note && c.note !== "started") out.push({key: "s" + c.id, who: c.receiver, at: c.stopped || Infinity, text: c.note, now: !c.stopped, held: c.stopped});
  }
  const shown = new Set(); // the same video is often named in several messages: it is shown where it came first
  for (const m of [...out].sort((a, b) => a.at - b.at)) { m.files = (m.from?.files || []).filter(f => f.where === (m.key[0] === "m" ? "message" : m.key[0] === "r" ? "result" : "") && !shown.has(f.key)); m.files.forEach(f => shown.add(f.key)); }
  for (const e of echoes) if (e.page === ui.project) out.push({key: e.key, who: "owner", to: e.to, at: e.at, text: e.text, sending: true});
  out.sort((a, b) => a.at - b.at);
  const asked = i => { const m = out[i], own = x => x.calls?.includes(m.from); let j = i - 1; if (m.key[0] !== "r" || m.from.kind === "callback") return false; for (const src = out.find(own); j >= 0 && out[j] !== src && out[j].key[0] === "r" && src?.calls.includes(out[j].from);) j--; return j >= 0 && own(out[j]); }; // it stands right under what it answers
  out.forEach((m, i) => { m.about = m.key[0] === "r" && m.about && !asked(i) ? m.about.replace(/\s+/g, " ").trim().slice(0, 300) : ""; });
  for (let i = 0; i < out.length; i++) { // "noted", "thanks": what the AIs only confirm to each other is one line until you open it
    let n = i; while (out[n]?.small) n++;
    if (n > i) { const few = out.slice(i, n); out.splice(i, n - i, {key: "q" + few[0].from.id, who: few[0].who, at: few.at(-1).at, text: few.map(m => m.text).join("\n"), few}); }
  }
  const wrong = m => (m.calls || []).map(c => errors.get("m" + c.id)).find(Boolean);
  const early = out.length - ui.count, newest = early > 0 ? out.slice(early) : out;
  rows($("talk"), [...(early > 0 ? [["early", early, {early}]] : []), ...newest.map(m => { return [m.key, [m.text.length, m.at, m.now && m.text, m.to, (m.calls || []).map(c => c.state === "ringing" && [c.later, c.queue, c.held, c.room]), m.held, drawnFiles(m.files), m.sending, m.bad, m.about, ui.wide.has(m.key), wrong(m), by(m)], m]; })], m => {
    if (m.early) return h("li", {key: "early"}, h("button", {class: "more", do: "early"}, `Show ${m.early > 40 ? 40 : m.early} earlier`));
    if (m.few) return h("li", {key: m.key, class: "few"}, h("div", {}, h("button", {class: "more", do: "wide", "data-v": m.key, "aria-expanded": String(ui.wide.has(m.key))}, `${m.few.length === 1 ? "1 short confirmation" : m.few.length + " short confirmations"} between your AIs`),
      ui.wide.has(m.key) && m.few.map(x => [h("p", {class: "by"}, `${by(x)}, ${clock(x.at)}`), x.about && h("p", {class: "onto"}, x.about), h("p", {class: "words"}, x.text)])));
    const all = ui.wide.has(m.key), short = m.text.slice(0, 600), long = m.text.length > 600 || m.text.split("\n").length > 8;
    return h("li", {key: m.key, class: (m.who === "owner" ? "mine" : "") + (m.sending ? " sending" : "")}, badge(m.who), h("div", {}, h("p", {class: "by"}, `${by(m)}, ${m.now ? "now" : m.sending ? "sending" : clock(m.at)}${m.quiet ? ", no answer" : m.bad ? ", not done" : m.held ? ", then on hold" : ""}`), m.about && h("p", {class: "onto"}, m.about),
      h("p", {class: "words" + (long && !all ? " clip" : "")}, all ? m.text : short), long && h("button", {class: "more", do: "wide", "data-v": m.key}, all ? "Show less" : "Show all"), files(m.from?.id, m.files),
      (m.calls || []).filter(c => c.state === "ringing").map(c => h("div", {class: "acts", key: "ring" + c.id}, h("span", {class: "soft"}, (m.to.length > 1 && !c.queue ? called(w, c.receiver) + ": " : "") + (c.kind === "stop" ? "Not heard yet" : c.held ? state.paused ? "Paused" : switchedOff(c) ? `Waits until you switch ${called(w, c.receiver)} on` : "Waits until you press Continue" : c.room ? "A heavy job. Waits until your PC has room" : c.later ? "Goes on at " + clock(c.later) : c.queue ? `Waits until ${called(w, c.receiver)} is free` : "Ringing")), c.room && h("button", {class: "more", do: "anyway", "data-v": c.id}, "Start it anyway"), c.kind !== "stop" && h("button", {class: "more", do: "cancel_ring", "data-v": c.id}, "Cancel"))), wrong(m) && h("p", {class: "error"}, wrong(m))));
  });
}

// ---- a project with a task list
function drawBoard(p) {
  const over = p.tasks.filter(t => ["done", "skipped"].includes(t.state)).length, k = p.key, off = busy.has(k);
  const b = (text, cls, does, n) => h("button", {class: cls, do: "board", "data-v": does, "data-n": n, disabled: off}, text);
  const hand = (does, now, n) => h("div", {class: "hand", key: "hand" + (n || "")}, h("select", {"aria-label": "Give it to"}, state.agents.map(a => h("optgroup", {label: both(a.name)}, [a.name, ...state.chats.filter(c => c.agent === a.name).map(c => c.address)].filter(x => x !== now).map(x => h("option", {value: x}, x.includes(":") ? label(x) : "Main chat"))))), b("Hand it over", "line", does, n));
  return h("div", {class: "board", key: "board"}, h("p", {class: "soft"}, p.tasks.length && p.state === "running" ? `${over} of ${p.tasks.length} tasks done` : BOARD[p.state]), p.tasks.length > 0 && h("progress", {max: p.tasks.length, value: over, "aria-label": "Tasks done"}), p.note && h("p", {class: "words"}, p.note),
    p.lead_late && h("p", {}, `${label(p.lead)} hasn't started. Its usage may have run out. Choose another lead:`), p.lead_late && hand("project_lead", p.lead),
    h("ol", {class: "tasks"}, p.tasks.map(t => { const after = t.after.filter(n => p.tasks.some(x => x.n === n && !["done", "skipped"].includes(x.state)));
      return h("li", {key: "t" + t.n, class: t.state}, h("details", {}, h("summary", {}, badge(t.who), h("span", {}, `${t.n}. ${t.title}`), h("span", {class: "soft"}, t.late ? "Not started" : TASK[t.state])),
        h("div", {class: "inside"}, h("p", {class: "soft"}, label(t.who) + (t.state === "waiting" && after.length ? `, after task ${list(after.map(String))}` : "")), h("p", {class: "words"}, t.details), t.result && h("p", {class: "words"}, t.result),
          t.late && h("p", {}, `${label(t.who)} hasn't started. Its usage may have run out, or it is busy with something else.`),
          t.asked === 2 && h("div", {class: "acts"}, b("Try again", "go", "task_retry", t.n), b("Skip it", "line", "task_skip", t.n)), ["waiting", "working", "stuck"].includes(t.state) && hand("task_move", t.who, t.n)))); })),
    ["asking", "draft"].includes(p.state) && h("textarea", {rows: 2, id: "change", placeholder: "What should the lead change?", "aria-label": "Changes"}),
    h("div", {class: "acts"}, p.state === "asking" && b("Start the work", "go", "project_ok"), ["asking", "draft"].includes(p.state) && b("Ask for changes", "line", "project_change"), p.state === "running" && b("Pause", "line", "project_pause"), p.state === "paused" && b("Continue", "go", "project_resume")),
    h("p", {class: "error", role: "alert"}, errors.get(k) || ""));
}

// ---- chats
const address = () => state.agents.filter(a => !a.listed).flatMap(a => [{address: a.name, agent: a.name, title: a.main || "Main chat", project: "main chat"}]).concat(state.chats || []);
function drawChats() {
  const words = $("find").value.toLowerCase().split(/\s+/).filter(Boolean), all = address(), kept = (state.blocked || []).map(c => ({...c, kept: true}));
  if (ui.filter !== "all" && !state.agents.some(a => a.name === ui.filter)) ui.filter = "all";
  fill($("filters"), [["all", "All"], ...state.agents.map(a => [a.name, app(a.name)])].map(([v, t]) => h("button", {key: v, do: "filter", "data-v": v, "aria-pressed": String(ui.filter === v)}, t)));
  const fits = [...all, ...kept].filter(c => (ui.filter === "all" || c.agent === ui.filter) && words.every(x => `${c.agent} ${app(c.agent)} ${c.project} ${c.title}`.toLowerCase().includes(x)));
  if (!fits.length) fill($("chat-list"), [h("li", {class: "empty", key: "none"}, "No chat matches. Try fewer words.")]);
  else rows($("chat-list"), fits.map(c => [c.address, [c.title, c.project, ui.picked.has(c.address), c.kept, busy.has("k" + c.address), errors.get("k" + c.address)], c]), c => c.kept
    ? h("li", {class: "item", key: c.address}, badge(c.agent), h("div", {}, h("b", {}, c.title), h("p", {class: "soft"}, app(c.agent) + ", kept out. It can't ring others or be rung"), h("p", {class: "error", role: "alert"}, errors.get("k" + c.address) || "")), act("Let it in", "line", "chat_in", c.address, busy.has("k" + c.address)))
    : h("li", {key: c.address}, h("button", {class: "pick", do: "pick", "data-v": c.address, "aria-pressed": String(ui.picked.has(c.address))}, badge(c.agent),
    h("span", {}, h("b", {}, c.title), h("span", {class: "soft"}, app(c.agent) + (c.project && c.project !== "Outside of Project" && c.project !== c.title.toLowerCase() ? ", " + c.project : ""))), h("span", {class: "tick"}, icon("tick")))));
  const chosen = all.filter(c => ui.picked.has(c.address));
  $("ring").hidden = !chosen.length;
  const single = chosen.length === 1 && chosen[0].address.includes(":"), team = chosen.length > 1 && chosen.every(c => c.address.includes(":") || own(c.agent));
  fill($("chosen"), [h("span", {}, "To " + list(chosen.map(c => c.title === "Main chat" ? app(c.agent) : c.title))), chosen.length === 1 && act("See messages", "plain", "talk", chosen[0].address), team && act("Make a project", "plain", "team", ""), single && act("Keep it out", "plain", "chat_out", chosen[0].address)]);
}

// ---- AI apps
const STATUS = {ready: "Ready", working: "On a call", closed: "Closed, opens when rung", away: "PC offline", unplugged: "Not listening", visits: "Answers when you use it"};
function drawAis() {
  fill($("apps-list"), state.agents.map(a => {
    const k = "x" + a.name, name = app(a.name), deaf = a.status === "unplugged" && a.name === "claude", text = deaf ? a.new ? "Not connected yet. Tap Connect, then send the message that is waiting in Claude on your PC, and allow what it asks."
        : "Not listening. Tap Open, and its chat opens on your PC. If nothing happens there, type \"start listening\" in it."
      : a.name === "antigravity" && a.status === "closed" ? "Closed, opens when rung. The first time, switch RAABTA on in Antigravity under Automations."
      : a.status === "visits" ? a.seen ? `Connected, last used ${clock(a.seen)}. Calls to it wait until you open it and say "check your calls".` : `Added. Close and reopen ${real(a.name)} on your PC once, so that it connects.` : STATUS[a.status];
    return h("li", {class: "item app", key: a.name}, badge(a.name), ui.sure === k ? [h("div", {}, h("b", {}, `Remove ${name}?`), h("p", {}, `It is disconnected, and what it is doing for others stops. Its chats and files stay.`)), act("Remove", "line danger", "app_off", a.name, busy.has(k)), act("Keep", "plain", "sure", "")]
      : ui.sure === "nick " + a.name ? h("div", {class: "called"}, h("label", {}, `What do you want to call ${real(a.name)}?`, h("input", {id: "nick", maxlength: 24, autocomplete: "off", placeholder: real(a.name)})),
          h("p", {class: "error", role: "alert"}, errors.get(k) || ""), h("div", {class: "acts"}, act("Save", "go", "nick_save", a.name, busy.has(k)), act("Let it choose", "line", "nick_ask", a.name, busy.has(k)), act("Cancel", "plain", "sure", ""), act(`Remove ${name}`, "plain danger last", "sure", k)))
      : [h("button", {class: "who", do: "nick_open", "data-v": a.name, "aria-label": `${name}: change its name or remove it`}, h("span", {}, h("b", {}, name), h("span", {class: "soft"}, a.nick && !/[.]/.test(text || "") ? [real(a.name), text].filter(Boolean).join(", ").replace(/, ./, x => x.toLowerCase()) : text || "")), icon("next")),
          deaf && act(a.new ? "Connect" : "Open", "go", a.new ? "claude_new" : "claude_open", a.name, busy.has(k)), errors.get(k) && h("p", {class: "error", role: "alert"}, errors.get(k))]);
  }));
  const row = (n, text, button) => h("li", {class: "item", key: n}, n === "+" ? h("span", {class: "badge", "aria-hidden": "true"}, "+") : badge(n), h("div", {}, h("b", {}, n === "+" ? "Another AI" : real(n)), h("p", {}, text), h("p", {class: "error", role: "alert"}, errors.get("x" + n) || "")), button);
  fill($("can-add"), [...(state.can_add || []).filter(a => !a.pair || !line || !state.agents.some(x => x.name === a.name)).map(a => a.off ? row(a.name, !a.fresh ? "Disconnected by you. Its chats are still there" : a.name === "muse" ? "Runs on its own computer, so it needs the line to your phone" : "Not found on your PC when RAABTA was set up", act("Add", "go", "app_on", a.name, busy.has("x" + a.name)))
    : a.pair ? row(a.name, line ? "Connect it in the app on your PC" : "Runs on its own computer. Copy one message into it", !line && act("Connect", "go", "app_pair", a.name, busy.has("x" + a.name)))
    : row(a.name, a.found ? "Found on your PC" : "Not on your PC yet. Install it there and open it once", a.found && act("Add", "go", "app_add", a.name, busy.has("x" + a.name)))),
    row("+", line ? "Any AI app with MCP can be added in the app on your PC" : "Any AI app on this PC with MCP. Copy one message into it", !line && act("Copy", "line", "app_other", "+", busy.has("x+")))]);
}
async function copy(message, where) {
  const box = $("copy-text");
  box.value = message; box.hidden = false;
  try { await navigator.clipboard.writeText(message); $("copied").textContent = "Copied. " + where; }
  catch { box.focus(); box.select(); $("copied").textContent = "Copy the text below. " + where; }
}

// ---- settings
let mine = ""; // which files of the app this page has
let limit = null, limitTimer = 0, pausing = null, deciding = null; // limit: what you just chose, until the PC has heard it. 0: none
const perHour = () => limit ?? state.per_hour ?? 0;
const drawVersion = () => { $("version").textContent = `Version ${[state.update?.mine, mine].filter(Boolean).join(", ")}`; };
function drawSettings() {
  drawVersion();
  $("limited").setAttribute("aria-checked", String(perHour() > 0));
  $("limit-row").hidden = !perHour();
  $("limit").textContent = perHour();
  $("decide-row").hidden = state.decide === undefined;
  $("decide").setAttribute("aria-checked", String(deciding ?? !!state.decide));
  $("pause").setAttribute("aria-checked", String(pausing ?? state.paused));
}
function setLimit(to) { // the number moves at once; the PC hears it when you stop tapping
  limit = to;
  drawSettings(); clearTimeout(limitTimer);
  limitTimer = setTimeout(async () => {
    const mine = limit;
    $("settings-error").textContent = "";
    try { const r = await api("/app/limit", {calls: mine}); if (!r.queued) state.per_hour = mine; } catch (e) { $("settings-error").textContent = say(e); }
    if (limit === mine) limit = null;
    drawSettings(); refresh();
  }, 500);
}

// ---- a new project
let form = null, starting = "";
const appsNow = () => state.agents.filter(a => a.status !== "away" || line);
const own = a => !["claude", "antigravity"].includes(a); // answers on one line, so it needs no chat for the project
const chatsIn = (folder, a) => (state.folders.find(f => f.path === folder)?.chats || []).filter(c => c.startsWith(a + ":"));
function freshForm() {
  form = {folder: "new", who: appsNow().map(a => a.name).filter(a => !own(a)).slice(0, 2), lead: "", chat: {}, list: false, auto: false, chats: state.chats || [], kept: state.blocked || []}; // the list stays as it is while you choose from it
}
function beside(a) { // the chat you most likely mean: the one that shares a folder with a chat you picked
  for (const c of Object.values(form.chat).flat()) if (c && !c.endsWith(":new")) for (const f of state.folders) if (f.chats.includes(c)) { const x = f.chats.find(y => y.startsWith(a + ":")); if (x) return x; }
  return "";
}
const picks = a => own(a) ? [a] : form.chat[a] ?? [beside(a)]; // its chats in this project. Empty: you still have to choose
const seats = () => form.who.flatMap(a => picks(a).map((at, i, all) => ({id: a + " " + i, a, i, at, name: all.length < 2 ? app(a) : `${app(a)} (${at.endsWith(":new") ? "new chat" : at ? brief(label(at)) : "not chosen yet"})`})));
function drawSheet() {
  if (!form || !form.chats.length && state.chats?.length) freshForm();
  const f = form, goal = $("goal").value.trim(), all = seats(), missing = all.filter(s => s.at.endsWith(":new"));
  $("folder-box").hidden = !missing.length;
  const box = $("folder"), options = [["new", "New folder"], ...state.folders.map(x => [x.path, last(x.path)]), ["path", "Another folder"]], key = JSON.stringify(options);
  if (box.source !== key) { box.source = key; box.replaceChildren(...options.map(([v, t]) => new Option(t, v))); }
  if (box.value !== f.folder) box.value = f.folder;
  $("folder-path").hidden = f.folder !== "path";
  $("folder-note").textContent = f.folder === "path" ? "" : f.folder === "new" ? (state.root ? `Made in ${windows(state.root)}, with the project's name.` : "") : windows(f.folder);
  fill($("who"), appsNow().map(a => h("button", {key: a.name, do: "who", "data-v": a.name, "aria-pressed": String(f.who.includes(a.name))}, badge(a.name), both(a.name))));
  const long = c => c.title + (c.project && c.project !== "Outside of Project" && c.project !== c.title ? ` (${c.project})` : "");
  fill($("which"), f.who.filter(a => !own(a)).flatMap(a => { const here = picks(a), one = (at, i) => { const mine = l => (l || []).filter(c => c.agent === a && (c.address === at || !here.includes(c.address))), there = at === a + ":new" && f.folder !== "new" && chatsIn(f.folder, a).filter(c => !here.includes(c))[here.slice(0, i).filter(x => x === at).length];
    const can = [["", "Choose a chat"], [a + ":new", "New chat"], ...mine(f.chats).map(c => [c.address, long(c)]), ...mine(f.kept).map(c => [c.address, long(c) + ", kept out until now"])];
    return h("div", {key: a + i, class: "pick-chat"}, h("label", {}, here.length > 1 ? `Chat ${i + 1} in ${real(a)}` : "Chat in " + real(a), h("select", {"data-app": a, "data-i": i, "data-now": at}, can.map(([v, t]) => h("option", {value: v, selected: v === at}, t))),
      at === a + ":new" && h("span", {}, a === "claude" ? "It opens on your PC. You confirm it there once." : there ? `It uses "${label(there)}", the chat it already has in this folder.` : "You open the folder there once; the app tells you when.")), i > 0 && h("button", {class: "more", do: "seat_less", "data-v": a + " " + i, "aria-label": `Leave out chat ${i + 1} in ${real(a)}`}, "Leave it out")); };
    return [...here.map(one), here.every(Boolean) && h("button", {key: a + "more", class: "more", do: "seat_more", "data-v": a}, `One more chat in ${real(a)}`)]; }));
  for (const s of $("which").querySelectorAll("select")) if (s.value !== s.dataset.now) s.value = s.dataset.now;
  if (!all.some(s => s.id === f.lead)) f.lead = all[0]?.id || "";
  $("lead-box").hidden = all.length < 2 || !goal;
  $("until-box").hidden = !goal;
  $("goal-note").textContent = goal ? "" : missing.length ? "A new chat needs something to start with." : all.length === 1 ? "You can also leave it empty and write to it on the project's page." : "Leave it empty to only connect them. Nobody is rung then.";
  $("start").textContent = $("start").disabled ? "Starting" : goal || all.length < 2 ? "Start project" : "Connect them";
  $("auto-box").hidden = all.length < 2;
  $("with-auto").setAttribute("aria-checked", String(f.auto));
  $("list-box").hidden = !goal || all.length < 2;
  fill($("lead"), all.map(s => h("button", {key: s.id, do: "lead", "data-v": s.id, "aria-pressed": String(f.lead === s.id)}, s.name)));
  if (missing.length) f.list = false;
  $("with-list").disabled = missing.length > 0;
  $("with-list").setAttribute("aria-checked", String(f.list));
  $("list-note").textContent = missing.length ? "Possible once every AI has a chat." : "The lead writes a list, and work starts after your OK.";
}
$("sheet").onsubmit = async ev => {
  ev.preventDefault();
  const f = form, error = $("sheet-error"), goal = $("goal").value.trim(), name = $("name").value.trim(), button = $("start");
  const all = seats(), empty = all.find(s => !s.at), fresh = all.some(s => s.at.endsWith(":new"));
  error.textContent = !f.who.length ? "Pick at least one AI." : empty ? `Choose a chat in ${real(empty.a)}.` : fresh && !goal ? "Say what they should do, so that the new chat can start." : fresh && f.folder === "path" && !$("folder-path").value.trim() ? "Write the folder's path." : "";
  if (error.textContent || button.disabled) return;
  button.disabled = true; button.textContent = "Starting";
  try {
    const r = await api("/app/work_new", {goal, until: goal ? $("until").value.trim() : "", name, auto: f.auto && all.length > 1, folder: !fresh ? "" : f.folder === "path" ? $("folder-path").value.trim() : f.folder, members: [...all.filter(s => s.id === f.lead), ...all.filter(s => s.id !== f.lead)].map(s => s.at), list: f.list && !!goal && all.length > 1});
    $("sheet").reset(); form = null;
    if (r.queued) { history.back(); toast("Saved. It starts when your PC is back online"); }
    else {
      starting = r.board ? "b" + r.board : "w" + r.id;
      await refresh();
      openSheet(false);
      history.replaceState({project: starting}, "");
      go("home", starting);
      toast(goal || all.length < 2 ? "Project started" : "Connected");
    }
  } catch (e) { error.textContent = say(e); }
  button.disabled = false; button.textContent = $("goal").value.trim() ? "Start project" : "Connect them";
};

// ---- what the buttons do
const answer = (id, text) => { ui.write = 0; const c = state.calls.find(c => c.id === id); quick("c" + id, "reply", {id, text}, "Sent to " + app(c.sender)); };
const DO = {
  tab(v) { if (ui.project) history.state?.project ? history.replaceState(null, "") : 0; const again = ui.tab === v && !ui.project; go(v); if (again) $(v).scrollTo({top: 0, behavior: calm.matches ? "auto" : "smooth"}); },
  open(v) { openProject(v); }, back() { history.state?.project ? history.back() : go(ui.tab); },
  new() { history.pushState({...history.state, sheet: true}, ""); openSheet(true); }, close() { history.state?.sheet ? history.back() : openSheet(false); },
  look(v) { const [call, f] = JSON.parse(v); history.pushState({...history.state, view: true}, ""); look(call, f); }, look_close() { history.state?.view ? history.back() : closeView(); },
  talk(v) { openProject(placeOf(v)); if (find(ui.project)?.members.includes(v)) { ui.to = v; drawNow(); } }, all_talks() { ui.allTalks = true; drawNow(); }, seen(v) { gone.add(v); draw(); },
  found(v) { ui.found = ui.found === +v ? 0 : +v; drawNow(); },
  day(v) { ui.day = +v; today = null; drawNow(); }, today_all(v) { ui.dayWide.has(v) ? ui.dayWide.delete(v) : ui.dayWide.add(v); drawNow(); },
  yes(v) { answer(+v, "Yes"); }, no(v) { answer(+v, "No"); },
  give(v) { quick("c" + v, "give", {id: +v}, "Sent to Antigravity"); },
  choose(v) { const [id, i] = v.split(" ").map(Number); answer(id, state.calls.find(c => c.id === id).asked.choices[i]); },
  write(v) { ui.write = +v; drawNow(); if (ui.write) document.querySelector(".screen.on #answer")?.focus(); },
  reply(v, b) { const box = b.closest(".ask").querySelector("textarea"), text = box.value.trim(); text ? answer(+v, text) : box.focus(); },
  approve(v) { quick("c" + v, "approve", {id: +v}, "OK, it goes on"); }, cancel(v) { ui.write = 0; quick("c" + v, "cancel", {id: +v}, "Cancelled"); },
  take_over(v) { const c = state.calls.find(c => c.id === +v); quick("c" + v, "take_over", {id: +v}, app(c.helper) + " takes over"); },
  async seat(v, b) { const box = b.previousElementSibling, [id, was] = v.split(" "); await slow("n" + v, "work_chat", {id: +id, chat: box.value, was}, "The project uses this chat now"); if (errors.has("n" + v)) toast(errors.get("n" + v)); },
  reopen(v) { slow("c" + v, "approve", {id: +v}, "Opened on your PC"); }, back_again(v) { slow("a" + v, "back", {chat: v}, app(v) + " is told what was done"); },
  async chat_in(v) { await slow("k" + v, "chat_in", {chat: v}, "It is in"); }, chat_no(v) { quick("k" + v, "chat_no", {chat: v}, "It stays out"); },
  async chat_out(v) { if (await slow("o" + v, "chat_out", {chat: v}, "It is kept out")) ui.picked.delete(v); $("ring-error").textContent = errors.get("o" + v) || ""; draw(); },
  team() { freshForm(); const all = address().filter(c => ui.picked.has(c.address)); form.who = [...new Set(all.map(c => c.agent))]; for (const c of all) if (!own(c.agent)) (form.chat[c.agent] ||= []).push(c.address); $("goal").value = $("message").value; $("message").value = ""; ui.picked.clear(); DO.new(); },
  async auto(v) { const w = find(v), on = !switched(w); flips.set(v, on); errors.delete("s" + v); drawNow(); try { const r = await api("/app/work_auto", {id: w.id, on}); if (!r.queued) w.auto = on; toast(on ? "They are told, and share the work from now on" : "They are told to ring less"); await refresh(); } catch (e) { errors.set("s" + v, say(e)); } flips.delete(v); draw(); },
  async halt(v) { if (await slow("h" + v, "work_stop", {id: find(v).id}, "Told to stop")) drawNow(); }, carry_on(v) { slow("h" + v, "work_go", {id: find(v).id}, "They carry on"); },
  each(v) { ui.each = PAGES[v] || !!v; seenAt = 0; drawNow(); $("project-body").scrollTop = v || find(ui.project)?.board ? 0 : $("project-body").scrollHeight; },
  each_all(v) { ui.eachWide.has(v) ? ui.eachWide.delete(v) : ui.eachWide.add(v); drawNow(); },
  async ai(v) { // an AI in or out of one project
    if (flips.has(v)) return;
    const [k, a] = v.split(" "), w = find(k), on = offIn(w, a);
    flips.set(v, on); errors.delete(v); drawNow();
    try { const r = await api("/app/work_ai", {id: w.id, app: a, on}); toast(r.queued ? "Saved. It is sent when your PC is back online" : `${called(w, a)} is ${on ? "on" : "off"} in this project`); if (!r.queued) w.off = on ? w.off.filter(x => x !== a) : [...(w.off || []), a]; await refresh(); }
    catch (e) { errors.set(v, say(e)); }
    flips.delete(v); draw();
  },
  lead_on(v) { const [k, m] = v.split(" "); slow(v, "work_lead", {id: find(k).id, member: m}, called(find(k), m) + " leads from now on"); },
  people() { DO.each("1"); DO.join_open(ui.project); },
  note_save(v) { const w = find(v), d = noteDraft.get(v); slow("note" + v, "work_note", {id: w.id, text: d.text, was: d.was}, "Saved. They read it with their next call").then(r => { if (r) { noteDraft.delete(v); draw(); } }); },
  note_undo(v) { noteDraft.delete(v); errors.delete("note" + v); drawNow(); },
  changed_all(v) { ui.wide.has(v) ? ui.wide.delete(v) : ui.wide.add(v); drawNow(); },
  morning_ok() { quick("morning", "morning_seen", {}, "Have a good day"); }, morning_all() { go("today"); },
  fine(v) { quick("h" + v, "chatter_ok", {id: +v}, "OK, they go on"); }, chat_stop(v) { quick("h" + v, "chatter_stop", {id: +v}, "Told to stop"); },
  plan_open(v) { const w = v && find(v); ui.plan = w ? {key: v, who: w.members.find(m => !m.includes(":new-")), only: "", every: "day", day: "0", date: dateOf(Date.now() + 864e5), at: "09:00"} : null; errors.delete("plan" + ui.project); drawNow(); if (v) document.querySelector(".join")?.scrollIntoView({block: "start", behavior: calm.matches ? "auto" : "smooth"}); },
  plan_who(v) { ui.plan.who = v; drawNow(); },
  async plan_save(v) {
    const w = find(v), f = ui.plan, k = "plan" + v, text = $("plan-text").value.trim(), url = f.only === "site" && $("plan-url").value.trim(), at = $("plan-at")?.value || "";
    const wrong = !text ? "Say what it should do." : f.only === "site" && !url ? "Write the address of the website." : !+f.every && !at ? "Choose a time." : "";
    if (wrong) { errors.set(k, wrong); drawNow(); return; }
    const rule = +f.every ? {every: "minutes", n: +f.every} : {every: f.every, at, ...(f.every === "week" ? {day: +f.day} : f.every === "once" ? {date: $("plan-date").value} : {})};
    if (await slow(k, "plan_add", {id: w.id, who: f.who, text, rule, check: f.only === "news" ? {kind: "news"} : f.only ? {kind: "site", url: /^https?:/i.test(url) ? url : "https://" + url} : null}, "Planned")) { ui.plan = null; draw(); $("project-body").scrollTop = 0; }
  },
  plan_drop(v) { slow("p" + v, "plan_drop", {id: +v}, "Taken off"); },
  join_open(v) { ui.join = v ? {key: v, app: (l => l.find(a => !find(v).members.some(m => kin(m) === a)) || l.find(a => !own(a)))(appsNow().map(a => a.name))} : null; errors.delete("add" + ui.project); drawNow(); if (v) document.querySelector(".join")?.scrollIntoView({block: "start", behavior: calm.matches ? "auto" : "smooth"}); },
  join_app(v) { ui.join = {...ui.join, app: v, chat: undefined}; errors.delete("add" + ui.project); drawNow(); },
  async join_go(v) {
    const w = find(v), f = ui.join, k = "add" + v, at = f.chat ?? joinChat(w, f.app), fresh = at.endsWith(":new");
    errors.set(k, !at ? `Choose a chat in ${real(f.app)}.` : fresh && !w.folder && !f.folder ? "Choose a folder for the new chat." : "");
    if (errors.get(k)) return drawNow();
    if (await slow(k, "work_join", {id: w.id, member: at, text: $("join-text").value.trim(), folder: f.folder}, fresh && f.app === "claude" ? "Opened on your PC. Confirm it there" : fresh ? "Added. Open its chat on your PC" : app(f.app) + " is in this project")) { ui.join = null; drawNow(); }
  },
  async leave(v) { const [k, a] = v.split(" "); if (await slow(v, "work_leave", {id: find(k).id, app: a}, called(find(k), a) + " is out of this project")) { ui.sure = ""; if (find(k)?.members.length === 1) ui.to = ""; } drawNow(); },
  with_auto() { form.auto = !form.auto; drawNow(); },
  join(v) { quick("j" + v, "app_ok", {name: v}, app(v) + " is in"); }, join_no(v) { quick("j" + v, "app_no", {name: v}, "Not let in"); },
  anyway(v) { slow("m" + v, "anyway", {id: +v}, "It starts now"); },
  cancel_ring(v) { slow("m" + v, "cancel", {id: +v}, "Cancelled"); },
  early() { const b = $("project-body"), below = b.scrollHeight - b.scrollTop; ui.count += 40; drawNow(); b.scrollTop = b.scrollHeight - below; }, // what you were reading stays where it was
  facts() { ui.facts = !ui.facts; ui.sure = ""; drawNow(); if (ui.facts) $("project-body").scrollTo({top: 0, behavior: calm.matches ? "auto" : "smooth"}); },
  sure(v) { ui.sure = v; drawNow(); }, to(v) { ui.to = v; drawNow(); }, wide(v) { ui.wide.has(v) ? ui.wide.delete(v) : ui.wide.add(v); drawNow(); },
  async drop(v) { const w = find(v); if (await slow("d" + v, w.board ? "project_stop" : "work_remove", {id: w.id}, w.board ? "Project stopped" : "Removed from the list")) DO.back(); },
  async board(v, b) {
    const p = find(ui.project), body = {id: p.id}, n = +b.dataset.n;
    if (n) body.n = n;
    if (v === "task_move" || v === "project_lead") {
      body.to = b.previousElementSibling.value;
      const t = p.tasks.find(t => t.n === n);
      if (t && t.state === "working" && !t.late && !confirm(`${label(t.who)} may still be working on this. Give it to ${label(body.to)} anyway?`)) return;
    }
    if (v === "project_change") { body.text = $("change").value.trim(); if (!body.text) return $("change").focus(); }
    if (await slow(p.key, v, body, "Done") && v === "project_change" && $("change")) $("change").value = "";
  },
  filter(v) { ui.filter = v; drawNow(); }, pick(v) { ui.picked.has(v) ? ui.picked.delete(v) : ui.picked.add(v); $("ring-error").textContent = ""; drawNow(); },
  nick_open(v) { errors.delete("x" + v); ui.sure = "nick " + v; drawNow(); $("nick").value = nick(v) || ""; $("nick").select(); },
  async nick_save(v) { const name = $("nick").value.trim(); if (await slow("x" + v, "nick", {agent: v, name}, name ? "Saved" : "Its own name again")) ui.sure = ""; draw(); },
  async nick_ask(v) { if (await slow("x" + v, "nick_ask", {agent: v}, real(v) + " is asked to choose")) ui.sure = ""; draw(); },
  async app_off(v) { await slow("x" + v, "app_remove", {name: v}, app(v) + " removed"); ui.sure = ""; draw(); },
  claude_new(v) { slow("x" + v, "claude_new", {}, "Opening Claude on your PC"); }, claude_open(v) { slow("x" + v, "claude_open", {}, "Opening Claude on your PC"); },
  update_open() { slow("update", "update_open", {}, "Opening the page on your PC"); }, update_later(v) { localStorage.setItem("later", v); draw(); },
  app_on(v) { slow("x" + v, "app_on", {name: v}, app(v) + " added"); }, app_add(v) { slow("x" + v, "app_add", {name: v}, app(v) + " added"); },
  async app_pair(v) {
    const r = await slow("x" + v, "relay_pair", {agent: v}, "Message made");
    if (r?.message) { copy(r.message, `Paste it into ${real(v)} within 10 minutes. It works once, so don't share it.`); setTimeout(() => { $("copy-text").hidden = true; $("copy-text").value = $("copied").textContent = ""; }, 600000); }
  },
  async app_other() { const r = await slow("x+", "setup_message", {}, "Message made"); if (r?.message) copy(r.message, "Paste it into the AI app you want to add. You then let it in under Home."); },
  limit(v) { const now = perHour(); setLimit(Math.min(100, Math.max(5, +v > 0 ? Math.floor(now / 5) * 5 + 5 : Math.ceil(now / 5) * 5 - 5))); },
  desk_to(v) { const [id, work] = v.split(" ").map(Number); slow("u" + id, "desk_to", {id, work}, "Sent. The answer comes in that project"); }, desk_all(v) { ui.wide = +v; drawNow(); }, desk_drop(v) { quick("u" + v, "desk_drop", {id: +v}, "Not sent"); },
  async decide() {
    deciding = !(deciding ?? state.decide); $("settings-error").textContent = ""; drawSettings();
    try { const r = await api("/app/decide", {on: deciding}); if (!r.queued) state.decide = deciding; } catch (e) { $("settings-error").textContent = say(e); }
    deciding = null; draw(); refresh();
  },
  mic(v) {
    if (ear && ear.box.id === v) { if (!ear.done) { ear.done = true; ear.run.stop(); } return drawEar(); } // the last words may still come
    deaf(); $(v).form.querySelector(".error").textContent = ""; ear = {box: $(v)}; hear(); drawEar();
  },
  tongue(v) { localStorage.setItem(VOICE, v); if (ear) { const box = ear.box; deaf(); ear = {box}; hear(); } drawEar(); },
  limited() { setLimit(perHour() ? 0 : 15); },
  async pause() {
    pausing = !(pausing ?? state.paused); $("settings-error").textContent = ""; drawSettings();
    try { await api(pausing ? "/app/pause" : "/app/resume", {}); state.paused = pausing; } catch (e) { $("settings-error").textContent = say(e); }
    pausing = null; draw(); refresh();
  },
  seat_more(v) { form.chat[v] = [...picks(v), ""]; drawNow(); }, seat_less(v) { const [a, i] = v.split(" "); form.chat[a] = picks(a).filter((x, n) => n !== +i); $("sheet-error").textContent = ""; drawNow(); },
  who(v) { form.who = form.who.includes(v) ? form.who.filter(a => a !== v) : [...form.who, v]; $("sheet-error").textContent = ""; drawNow(); }, lead(v) { form.lead = v; drawNow(); }, with_list() { form.list = !form.list; drawNow(); },
};
document.addEventListener("click", e => { const b = e.target.closest("[data-do]"); if (b && !b.disabled && state) DO[b.dataset.do](b.dataset.v, b); });
document.addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.id === "nick") { e.preventDefault(); return document.querySelector("[data-do=nick_save]")?.click(); }
  if (e.key === "Escape") { if (looking_at) DO.look_close(); else if (ui.sheet) DO.close(); else if (ui.write) DO.write(0); }
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && wide.matches && ["message", "tell-text", "desk-text"].includes(e.target.id)) { e.preventDefault(); e.target.form.requestSubmit(); }
});
$("find").oninput = () => draw();
$("goal").oninput = $("name").oninput = () => { $("sheet-error").textContent = ""; draw(); };
$("folder").onchange = e => { form.folder = e.target.value; drawNow(); if (form.folder === "path") $("folder-path").focus(); };
$("each").oninput = e => { if (e.target.id !== "note-text") return; const w = find(ui.project); noteDraft.set(w.key, {text: e.target.value, was: noteDraft.get(w.key)?.was ?? w.noted}); errors.delete("note" + w.key); drawNow(); };
$("each").onchange = e => { if (ui.plan && e.target.id.startsWith("plan-")) { ui.plan[e.target.id.slice(5)] = e.target.value; if (e.target.id === "plan-only") ui.plan.every = {news: "240", site: "60"}[ui.plan.only] || "day"; errors.delete("plan" + ui.plan.key); drawNow(); return; } const f = ui.join; if (!f) return; if (e.target.id === "join-chat") f.chat = e.target.value; else if (e.target.id === "join-folder") f.folder = e.target.value; else return; errors.delete("add" + f.key); drawNow(); };
$("which").onchange = e => { const {app: a, i} = e.target.dataset; form.chat[a] = picks(a).map((x, n) => n === +i ? e.target.value : x); $("sheet-error").textContent = ""; drawNow(); };

// ---- talking instead of typing. The browser's own voice service writes it into the box, RAABTA keeps no sound, and nothing goes out before you tap Send
const Ear = window.SpeechRecognition || window.webkitSpeechRecognition, VOICE = "raabta-voice";
const DEAF = {"not-allowed": "Allow the microphone for RAABTA in your browser, then tap the mic again.", "service-not-allowed": "This browser doesn't let RAABTA listen. Use the mic on your keyboard.", "audio-capture": "No microphone was found.", network: "The voice service can't be reached. Check your internet.", "language-not-supported": "This browser can't write that language."};
let ear = null; // {box, run, before, got, done}: the box you talk into
const tongue = () => localStorage.getItem(VOICE) || "en-IN";
function drawEar() {
  for (const b of document.querySelectorAll(".mic")) {
    const on = !!ear && !ear.done && ear.box.id === b.dataset.v, row = b.form.querySelector(".voice");
    b.hidden = !Ear; b.setAttribute("aria-pressed", String(on)); row.hidden = !on; row.querySelector("span").textContent = on ? "Listening. Tap the mic to stop" : "";
    for (const t of row.querySelectorAll("button")) t.setAttribute("aria-pressed", String(t.dataset.v === tongue()));
  }
}
function hear() { // it stops by itself after each sentence, so it starts again until you stop or say nothing
  const run = new Ear(), mine = ear;
  Object.assign(run, {lang: tongue(), interimResults: true, continuous: false});
  Object.assign(mine, {run, before: mine.box.value.trimEnd(), got: false});
  const current = () => ear === mine && mine.run === run;
  run.onresult = e => {
    if (!current()) return;
    const text = [...e.results].map(r => r[0].transcript).join("").trim();
    if (text) { mine.got = true; mine.box.value = (mine.before && mine.before + " ") + text; mine.box.scrollTop = mine.box.scrollHeight; }
  };
  run.onerror = e => { if (current() && DEAF[e.error]) { mine.done = true; mine.box.form.querySelector(".error").textContent = DEAF[e.error]; } };
  run.onend = () => { if (!current()) return; if (mine.got && !mine.done) return hear(); ear = null; drawEar(); };
  try { run.start(); } catch { ear = null; }
}
function deaf() { if (!ear) return; const run = ear.run; ear = null; try { run.abort(); } catch {} drawEar(); } // whatever is still coming no longer counts
document.addEventListener("submit", deaf, true);
document.addEventListener("input", e => { if (ear && e.isTrusted && e.target === ear.box) deaf(); });
document.addEventListener("click", e => { if (ear && !ear.box.form.contains(e.target)) deaf(); }, true);
document.addEventListener("visibilitychange", () => document.hidden && deaf());
drawEar();

async function send(names, text, error, box, page = "") { // what you wrote shows at once; if it can't be sent, it comes back
  error.textContent = ""; box.value = "";
  const w = page && find(page), work = !w || w.board ? undefined : w.other ? 0 : w.id; // an AI in several projects must know which one you mean
  const mine = {key: "e" + Date.now(), to: names, text, page, at: Date.now() / 1000};
  echoes.push(mine); draw();
  let queued = false, hidden = false;
  try { ({queued, hidden} = await api("/app/ring", {to: names, text, work})); if (queued || hidden) echoes = echoes.filter(x => x !== mine); names.forEach(n => ui.picked.delete(n)); } // in one go, so that each AI hears who else has it
  catch (x) { echoes = echoes.filter(y => y !== mine); error.textContent = say(x); if (!box.value) box.value = text; draw(); return; }
  toast(hidden ? HIDDEN : queued ? "Saved. It is sent when your PC is back online" : "Sent to " + (names.length > 1 ? names.length + " chats" : app(names[0])));
  draw(); refresh();
}
$("ring").onsubmit = ev => {
  ev.preventDefault();
  const text = $("message").value.trim(), names = address().map(c => c.address).filter(n => ui.picked.has(n));
  if (!text) return $("message").focus();
  if (names.length !== 1) return names.length && send(names, text, $("ring-error"), $("message"));
  $("message").value = ""; ui.picked.clear(); DO.talk(names[0]); // one chat: go where its answer will be
  const draft = $("tell-text").value;
  send(names, text, $("tell-error"), $("tell-text"), ui.project);
  $("tell-text").value = draft; $("project-body").scrollTop = $("project-body").scrollHeight;
};
$("desk").onsubmit = async ev => { // one box for everything: the PC finds the project and the AI
  ev.preventDefault();
  const box = $("desk-text"), text = box.value.trim(), error = $("desk-error"), button = $("desk").querySelector("button");
  if (!text || button.disabled) return box.focus();
  error.textContent = ""; button.disabled = true;
  try {
    const r = await api("/app/desk_tell", {text});
    if (box.value.trim() === text) box.value = "";
    await refresh();
    if (r.unsure) { box.blur(); $("home").scrollTo({top: 0}); }
    toast(r.hidden ? HIDDEN : r.queued ? "Saved. It is sent when your PC is back online" : r.unsure ? "Tap the project it is for" : `Sent to ${app(r.to)} in ${works().find(w => w.id === r.work)?.name || "your project"}`);
  } catch (e) { error.textContent = say(e); }
  button.disabled = false;
};
$("tell").onsubmit = ev => {
  ev.preventDefault();
  const text = $("tell-text").value.trim(), w = find(ui.project), real = w ? w.members.filter(m => !m.includes(":new-") && !offIn(w, m)) : [];
  if (!text) return $("tell-text").focus();
  send(ui.to === "all" ? real : [ui.to], text, $("tell-error"), $("tell-text"), ui.project);
  $("project-body").scrollTop = $("project-body").scrollHeight;
};
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  if (line) line.wake(); else if (localStorage.getItem(STORE)) refresh();
  draw();
});
setInterval(() => document.hidden || draw(), 30000); // "working, 6 min" keeps counting

// ---- phones, only in the app on the PC
let phoneCount = -1;
async function drawPhones() {
  let r;
  try { r = await api("/app/relay"); } catch { return; }
  $("phones").hidden = !r.on;
  fill($("browsers-list"), (r.browsers || []).map(b => h("li", {key: b.id}, h("span", {}, b.name + (b.here ? " (this one)" : "")), !b.here && act("Sign out", "plain", "browser_out", b.id, busy.has("b" + b.id)))));
  $("browsers").hidden = !r.browsers;
  const phones = r.phones || [];
  $("phones-text").textContent = !r.connected ? "The line to your phone isn't connected right now." : phones.some(p => !p.agent) ? "These can use the app from anywhere" : "No phone is added yet";
  $("add-phone").disabled = !r.connected;
  fill($("phones-list"), phones.map(p => h("li", {key: p.id}, h("span", {}, p.agent ? app(p.agent) + " (an AI)" : p.name), act("Remove", "plain", "unpair", p.id, busy.has("u" + p.id)))));
  if (phones.length > phoneCount && phoneCount >= 0) $("qr-box").hidden = true; // it was just used
  phoneCount = phones.length;
}
DO.browser_out = async v => { await slow("b" + v, "browser_out", {id: v}, "Signed out"); $("settings-error").textContent = errors.get("b" + v) || ""; drawPhones(); };
DO.unpair = async v => { await slow("u" + v, "relay_unpair", {id: v}, "Removed"); $("settings-error").textContent = errors.get("u" + v) || ""; drawPhones(); };
$("add-phone").onclick = async () => {
  $("settings-error").textContent = "";
  try {
    const {rows} = await api("/app/relay_pair", {}), c = $("qr"), edge = 4, size = 8, g = c.getContext("2d");
    c.width = c.height = (rows.length + edge * 2) * size;
    g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); g.fillStyle = "#000";
    rows.forEach((row, y) => [...row].forEach((x, i) => { if (x === "1") g.fillRect((i + edge) * size, (y + edge) * size, size, size); }));
    $("qr-box").hidden = false;
    setTimeout(() => { $("qr-box").hidden = true; }, 600000);
  } catch (e) { $("settings-error").textContent = "No code was made. " + say(e); }
};

// ---- alerts, only on a phone
const ALERTS = "raabta-alerts";
let alertsChecked = false;
const canAlert = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function drawAlerts() {
  const on = !!localStorage.getItem(ALERTS) && canAlert() && Notification.permission === "granted";
  $("alerts").hidden = false;
  $("alerts-button").hidden = !canAlert();
  $("alerts-button").setAttribute("aria-checked", String(on));
  $("alerts-text").textContent = canAlert() ? "When a project needs you or finishes. They never show what was said."
    : /iPhone|iPad/.test(navigator.userAgent) ? "To get alerts, first add this app to your Home Screen and open it from there." : "This browser can't show alerts.";
}

async function subscribe(hello) {
  const reg = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  const {key} = await line.call("alerts_key", {}, false);
  let sub = await reg.pushManager.getSubscription();
  if (sub && b64(new Uint8Array(sub.options.applicationServerKey)) !== key) { await sub.unsubscribe(); sub = null; } // made for another PC
  sub = sub || await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: unb64(key)});
  await line.call("alerts_on", {...sub.toJSON(), hello}, false);
}

$("alerts-button").onclick = async () => {
  const button = $("alerts-button"), error = $("settings-error"), was = button.getAttribute("aria-checked") === "true";
  error.textContent = ""; button.disabled = true; button.setAttribute("aria-checked", String(!was));
  try {
    if (was) {
      await line.call("alerts_off", {}, false);
      localStorage.removeItem(ALERTS);
      const reg = await navigator.serviceWorker.getRegistration(), sub = reg && await reg.pushManager.getSubscription();
      if (sub) await sub.unsubscribe();
    } else if (await Notification.requestPermission() !== "granted") {
      error.textContent = "Notifications are blocked for this app. Allow them in your browser's settings for this site, then try again.";
    } else {
      await subscribe(true);
      localStorage.setItem(ALERTS, "1");
    }
  } catch (e) { error.textContent = "That didn't work. " + say(e); }
  button.disabled = false;
  drawAlerts();
};

// ---- staying up to date: phones keep an app open for days, so it looks for a newer version itself
let looking = false;
async function update() {
  if (looking || document.hidden) return;
  looking = true;
  try {
    const files = await Promise.all(["/", "/app.js", "/app.css", "/line.js"].map(async f => {
      const r = await fetch(f, {cache: "no-cache"});
      if (!r.ok) throw new Error("not available");
      return r.text();
    }));
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(files.join("\n"))));
    const now = [...hash.slice(0, 3)].map(b => b.toString(16).padStart(2, "0")).join("");
    if (!mine) mine = now;
    if (state) drawVersion();
    const typing = [...document.querySelectorAll("textarea:not([readonly]), input")].some(e => e.value.trim()) || ui.sheet || looking_at || !$("qr-box").hidden;
    const last = Number(sessionStorage.getItem("updated") || 0);
    if (now !== mine && !typing && Date.now() - last > 60000) { // never lose what you are writing, and never go round in circles
      sessionStorage.setItem("updated", Date.now());
      location.reload();
    }
  } catch { /* offline: next time */ }
  looking = false;
}
update();
setInterval(update, 300000);
document.addEventListener("visibilitychange", update);

// ---- starting
function deviceName() {
  const kind = /Android|iPhone|iPad/.exec(navigator.userAgent);
  return (kind ? kind[0] : "Browser") + ", " + DAY.format(new Date());
}

function startPhone() {
  drawAlerts();
  line = new Line(localStorage.getItem(PHONE), next => {
    localStorage.setItem(AGENTS, JSON.stringify(next.agents.map(a => a.name))); // names only; messages are not kept on the phone
    take(next);
  }, relayStatus);
}

function pairPhone(code) {
  $("signin").hidden = false;
  $("signin-text").textContent = "Pairing this phone with your PC.";
  const secret = newSecret();
  let sent = false;
  const temporary = new Line(code, () => {}, async s => {
    if (s.refused && localStorage.getItem(PHONE)) { temporary.stop(); return startPhone(); } // an old code, but already paired
    if (s.refused) { temporary.stop(); $("signin-text").textContent = "This code was already used or has expired. On your PC, go to Settings, choose Add a phone and scan the new code."; return; }
    if (s.connected && !s.pc) $("signin-text").textContent = "Your PC is offline. Turn it on, and pairing continues by itself.";
    if (!s.pc || sent) return;
    sent = true;
    try {
      await temporary.call("pair", {secret, name: deviceName()}, false);
      temporary.stop();
      localStorage.setItem(PHONE, secret);
      startPhone();
    } catch { sent = false; temporary.stop(); $("signin-text").textContent = "Pairing didn't finish. On your PC, go to Settings, choose Add a phone and scan the new code."; }
  });
}

history.replaceState(null, "", location.href);
go(["home", "today", "chats", "ais", "settings"].includes(sessionStorage.getItem("tab")) ? sessionStorage.getItem("tab") : "home");
(async () => {
  const code = new URLSearchParams(location.hash.slice(1)).get("pair");
  if (code) history.replaceState(null, "", "/");
  let mode = {relay: location.hostname !== "127.0.0.1"};
  try { mode = await (await fetch("/mode.json")).json(); } catch { /* offline: go by the address */ }
  if (mode.relay) {
    if (code && /^[A-Za-z0-9_-]{43}$/.test(code)) return pairPhone(code);
    if (localStorage.getItem(PHONE)) return startPhone();
    $("signin").hidden = false;
    $("signin-text").textContent = "This phone isn't paired. On your PC, open the app, go to Settings, choose Add a phone, and scan the code.";
    return;
  }
  if (code && !(localStorage.getItem(STORE) && await api("/app/relay").then(() => true, () => false))) { // already signed in: no second time
    try { localStorage.setItem(STORE, (await api("/app/pair", {code, name: deviceName()})).token); }
    catch (e) { if (!localStorage.getItem(STORE)) return signIn("Sign-in didn't work: " + e.message + "."); }
  }
  if (!localStorage.getItem(STORE)) return signIn("This device is not signed in.");
  await refresh();
  drawPhones();
  setInterval(() => document.hidden || drawPhones(), 4000);
})();
