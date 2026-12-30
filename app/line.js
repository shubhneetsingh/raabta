"use strict";
// The phone's side of the relay. Everything is locked here, before it leaves the phone.
const b64 = bytes => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64 = text => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
const newSecret = () => b64(crypto.getRandomValues(new Uint8Array(32)));

async function makeLocks(secret) {
  const base = await crypto.subtle.importKey("raw", unb64(secret), "HKDF", false, ["deriveBits", "deriveKey"]);
  const how = use => ({name: "HKDF", hash: "SHA-256", salt: new Uint8Array(), info: new TextEncoder().encode("switchboard " + use)});
  const key = (use, can) => crypto.subtle.deriveKey(how(use), base, {name: "AES-GCM", length: 256}, false, [can]);
  return {token: b64(new Uint8Array(await crypto.subtle.deriveBits(how("relay token"), base, 256))),
    toPc: await key("phone to pc", "encrypt"), toPhone: await key("pc to phone", "decrypt")};
}
async function lock(key, data) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const body = new Uint8Array(await crypto.subtle.encrypt({name: "AES-GCM", iv}, key, new TextEncoder().encode(JSON.stringify(data))));
  const all = new Uint8Array(12 + body.length);
  all.set(iv); all.set(body, 12);
  let out = "";
  for (let i = 0; i < all.length; i += 3000) out += b64(all.subarray(i, i + 3000)); // 3000 divides by 3, so the pieces join cleanly
  return out;
}
async function unlock(key, box) {
  const all = unb64(box);
  const out = new Uint8Array(await crypto.subtle.decrypt({name: "AES-GCM", iv: all.subarray(0, 12)}, key, all.subarray(12))), read = b => JSON.parse(new TextDecoder().decode(b));
  if (out[0] !== 1) return read(out);
  const end = 5 + new DataView(out.buffer).getUint32(1), d = read(out.subarray(5, end)); // text, and then a piece of a file as it is
  d.data.bytes = out.subarray(end);
  return d;
}

class Line {
  // onstate(state), onstatus({connected, pc, seen, refused})
  constructor(secret, onstate, onstatus) {
    Object.assign(this, {onstate, onstatus, waiting: new Map(), status: {connected: false, pc: false, seen: null, refused: false},
      newest: 0, delay: 1000, heard: 0, opened: 0, stopped: false, inbox: Promise.resolve()});
    this.ready = makeLocks(secret).then(k => { this.locks = k; this.open(); });
    this.beat = setInterval(() => this.check(), 10000);
  }
  set(change) { Object.assign(this.status, change); this.onstatus(this.status); }
  open() {
    const now = Date.now(), stuck = this.ws?.readyState === 0 && now - this.opened > 8000;
    if (this.stopped || !this.locks || (this.ws && this.ws.readyState < 2 && !stuck)) return;
    clearTimeout(this.again);
    if (now - this.opened < 1000) { this.again = setTimeout(() => this.open(), 1000); return; } // not more than once a second
    this.opened = now;
    if (stuck) { const old = this.ws; this.ws = null; old.close(); }
    const ws = this.ws = new WebSocket(location.origin.replace("http", "ws") + "/phone", ["switchboard", this.locks.token]);
    ws.onopen = () => { this.heard = Date.now(); };
    ws.onmessage = e => { this.heard = Date.now(); this.inbox = this.inbox.then(() => this.take(ws, e.data)).catch(() => {}); };
    ws.onclose = e => {
      if (ws !== this.ws) return;
      this.set({connected: false, pc: false, refused: e.code === 4403});
      this.delay = e.code === 4403 ? 30000 : Math.min(this.delay * 2, 30000);
      if (!this.stopped) this.again = setTimeout(() => this.open(), this.delay);
    };
  }
  check() {
    if (this.ws?.readyState === 0) this.open(); // gives up on one that hangs
    if (document.hidden || !this.ws || this.ws.readyState !== 1) return;
    if (Date.now() - this.heard > 45000) return this.renew();
    if (Date.now() - this.heard > 20000) this.ws.send("ping");
  }
  renew() { const old = this.ws; this.ws = null; if (old) old.close(); this.set({connected: false, pc: false}); this.open(); }
  wake() { // the phone is in your hand again. A line that slept can look open and be dead, so ask
    this.delay = 1000; this.open();
    const ws = this.ws, now = Date.now();
    if (!ws || ws.readyState !== 1) return;
    ws.send("ping");
    setTimeout(() => ws === this.ws && this.heard < now && this.renew(), 2500);
  }
  stop() { this.stopped = true; clearInterval(this.beat); clearTimeout(this.again); if (this.ws) this.ws.close(); }

  async take(ws, raw) {
    if (raw === "pong") return;
    const m = JSON.parse(raw);
    if (m.t === "pc") { this.delay = 1000; return this.set({connected: true, pc: m.on, seen: m.seen, refused: false}); }
    if (m.t === "box") {
      const d = await unlock(this.locks.toPhone, m.box);
      if (d.state) { if (d.at > this.newest) { this.newest = d.at; this.onstate(d.state); } return; }
      const w = this.waiting.get(d.re);
      if (d.more) { if (w) { w.heard(); w.onpart?.(d.data); } return; } // more is coming, so it isn't lost
      return this.settle(d.re, d.ok ? {data: d.data} : {error: d.error});
    }
    const said = {queued: {data: {queued: true}}, offline: {error: "your PC is offline"},
      full: {error: "too many messages are already waiting for your PC"}, slow: {error: "too many messages at once; wait a minute"}}[m.t];
    if (said) this.settle(m.id, said);
  }
  settle(id, {data, error}) {
    const w = this.waiting.get(id);
    if (!w) return;
    this.waiting.delete(id); clearTimeout(w.timer);
    error ? w.no(new Error(error)) : w.yes(data);
  }
  // A tap must arrive, also when the phone was just taken out of a pocket: this waits for the line, and replaces a dead one.
  async call(path, body, keep = true, onpart = null) {
    await this.ready;
    const id = crypto.randomUUID(), text = JSON.stringify({t: "msg", id, keep, box: await lock(this.locks.toPc, {n: id, at: Date.now() / 1000, path, body})});
    return new Promise((yes, no) => {
      const w = {yes, no, onpart, heard: () => { began = sent = Date.now(); }};
      let on = null, sent = 0, began = Date.now();
      const step = () => {
        const now = Date.now(), up = this.ws && this.ws.readyState === 1;
        const over = this.status.refused ? "this phone isn't paired any more" : !sent && now - began > 20000 ? "offline" : now - began > 45000 ? "no answer from your PC. See if it was done before you try again" : "";
        if (over) { this.waiting.delete(id); return no(new Error(over)); }
        if (!up) this.open();
        else if (on === this.ws && this.heard < sent && now - sent > (onpart ? 15000 : 4000)) this.renew(); // the relay didn't even answer the ping
        else if (on !== this.ws || now - sent > (onpart ? 20000 : 10000)) { on = this.ws; sent = now; on.send(text); on.send("ping"); } // the same number every time, so the PC never does it twice
        w.timer = setTimeout(step, 400);
      };
      this.waiting.set(id, w);
      step();
    });
  }
}
