// The relay: passes locked messages between paired phones and one PC. It cannot read them.
import { DurableObject } from "cloudflare:workers";

const DAY = 86_400_000, MAX_QUEUE = 50, PER_MINUTE = 60, PHONE_BYTES = 64_000, PC_BYTES = 1_000_000;
const TOKEN = /^[A-Za-z0-9_-]{43}$/;

async function sha256(text) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
  return [...d].map(b => b.toString(16).padStart(2, "0")).join("");
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path === "/mode.json") return Response.json({ relay: true });
    if (path !== "/pc" && path !== "/phone") return new Response("Not found", { status: 404 });
    if (request.headers.get("Upgrade") !== "websocket") return new Response("Expected a WebSocket", { status: 426 });
    const headers = new Headers({ Upgrade: "websocket" });
    if (path === "/pc") {
      const given = (request.headers.get("Authorization") || "").replace("Bearer ", "");
      // comparing hashes, so timing says nothing about the secret
      if (!env.PC_SECRET || await sha256(given) !== await sha256(env.PC_SECRET)) return new Response("Not allowed", { status: 403 });
      headers.set("X-Role", "pc");
    } else {
      const token = (request.headers.get("Sec-WebSocket-Protocol") || "").split(",").map(s => s.trim())[1] || "";
      if (!TOKEN.test(token)) return new Response("Not allowed", { status: 403 });
      headers.set("X-Role", "phone");
      headers.set("X-From", await sha256(token));
    }
    return env.LINE.get(env.LINE.idFromName("main")).fetch("https://line/", { headers });
  },
};

export class Line extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec(`create table if not exists devices (hash text primary key, until integer);
      create table if not exists queue (id integer primary key autoincrement, sender text, mid text, box text, at integer, unique (sender, mid));
      create table if not exists meta (name text primary key, value integer);`);
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong")); // answered while asleep
  }

  // ---- who is connected
  pc() {
    // a PC that lost power never says goodbye, so silence for 90 seconds counts as gone
    return this.ctx.getWebSockets("pc").find(ws => {
      const heard = this.ctx.getWebSocketAutoResponseTimestamp(ws)?.getTime() ?? 0;
      return ws.readyState === 1 && Date.now() - Math.max(heard, ws.deserializeAttachment().since) < 90_000;
    });
  }
  phones(hash) { return this.ctx.getWebSockets(hash ? "phone:" + hash : "phone").filter(ws => ws.readyState === 1); }
  known(hash) { return this.sql.exec("select 1 from devices where hash=? and (until is null or until>?)", hash, Date.now()).toArray().length > 0; }
  online() { return [...new Set(this.phones().map(ws => ws.deserializeAttachment().from))]; }
  send(ws, data) { try { ws.send(JSON.stringify(data)); } catch { /* it has just closed */ } }
  tellPhones(on) {
    const seen = this.sql.exec("select value from meta where name='seen'").toArray()[0]?.value ?? null;
    for (const ws of this.phones()) this.send(ws, { t: "pc", on, seen });
  }

  async fetch(request) {
    const role = request.headers.get("X-Role"), from = request.headers.get("X-From");
    const [client, server] = Object.values(new WebSocketPair());
    const headers = role === "phone" ? { "Sec-WebSocket-Protocol": "switchboard" } : {};
    if (role === "phone" && (!this.known(from) || this.phones(from).length >= 5)) {
      server.accept();
      server.close(this.known(from) ? 4429 : 4403, "refused");
      return new Response(null, { status: 101, webSocket: client, headers });
    }
    if (role === "pc") {
      for (const old of this.ctx.getWebSockets("pc")) { try { old.close(4409, "replaced"); } catch { /* already closed */ } }
      this.ctx.acceptWebSocket(server, ["pc"]);
      server.serializeAttachment({ role, since: Date.now() });
      this.send(server, { t: "phones", list: this.online() });
      this.tellPhones(true);
    } else {
      this.ctx.acceptWebSocket(server, ["phone", "phone:" + from]);
      server.serializeAttachment({ role, from, minute: 0, count: 0 });
      const pc = this.pc();
      this.send(server, { t: "pc", on: !!pc, seen: this.sql.exec("select value from meta where name='seen'").toArray()[0]?.value ?? null });
      if (pc) this.send(pc, { t: "phones", list: this.online() });
    }
    return new Response(null, { status: 101, webSocket: client, headers });
  }

  async webSocketMessage(ws, raw) {
    const who = ws.deserializeAttachment();
    if (typeof raw !== "string" || raw.length > (who.role === "pc" ? PC_BYTES : PHONE_BYTES)) return ws.close(4413, "too large");
    let m;
    try { m = JSON.parse(raw); } catch { return ws.close(4400, "bad message"); }
    who.role === "pc" ? this.fromPc(ws, m) : await this.fromPhone(ws, who, m);
  }

  fromPc(ws, m) {
    if (m.t === "to") {
      for (const p of this.phones(m.to)) this.send(p, { t: "box", box: m.box });
    } else if (m.t === "ack") {
      this.sql.exec("delete from queue where id=?", m.q);
    } else if (m.t === "devices") { // the PC decides who is paired
      this.sql.exec("delete from devices");
      for (const d of m.list) this.sql.exec("insert or replace into devices values (?,?)", d.hash, d.until ?? null);
      this.sql.exec("delete from queue where sender not in (select hash from devices) or at<?", Date.now() - DAY);
      for (const p of this.phones()) if (!this.known(p.deserializeAttachment().from)) p.close(4403, "unpaired");
      if (m.first) for (const q of this.sql.exec("select * from queue order by id").toArray())
        this.send(ws, { t: "msg", from: q.sender, id: q.mid, box: q.box, q: q.id });
    }
  }

  async fromPhone(ws, who, m) {
    if (m.t !== "msg" || typeof m.id !== "string" || m.id.length > 64 || typeof m.box !== "string") return ws.close(4400, "bad message");
    const minute = Math.floor(Date.now() / 60_000);
    who.count = who.minute === minute ? who.count + 1 : 1;
    who.minute = minute;
    ws.serializeAttachment(who);
    if (who.count > PER_MINUTE) return this.send(ws, { t: "slow", id: m.id });
    if (!this.known(who.from)) return ws.close(4403, "unpaired");
    const pc = this.pc();
    if (pc) return this.send(pc, { t: "msg", from: who.from, id: m.id, box: m.box });
    if (!m.keep) return this.send(ws, { t: "offline", id: m.id });
    this.sql.exec("delete from queue where at<?", Date.now() - DAY);
    if (this.sql.exec("select count(*) n from queue").one().n >= MAX_QUEUE) return this.send(ws, { t: "full", id: m.id });
    this.sql.exec("insert or ignore into queue (sender, mid, box, at) values (?,?,?,?)", who.from, m.id, m.box, Date.now());
    if (!(await this.ctx.storage.getAlarm())) await this.ctx.storage.setAlarm(Date.now() + DAY);
    this.send(ws, { t: "queued", id: m.id });
  }

  async alarm() { // nothing stays here longer than a day, even if nobody connects
    this.sql.exec("delete from queue where at<=?", Date.now() - DAY + 1000);
    const next = this.sql.exec("select min(at) a from queue").one().a;
    if (next) await this.ctx.storage.setAlarm(next + DAY);
  }

  webSocketClose(ws) { this.gone(ws); }
  webSocketError(ws) { this.gone(ws); }
  gone(ws) {
    const who = ws.deserializeAttachment();
    try { ws.close(); } catch { /* already closed */ }
    if (who.role === "pc") {
      if (this.ctx.getWebSockets("pc").some(o => o !== ws && o.readyState === 1)) return; // it has already reconnected
      this.sql.exec("insert or replace into meta values ('seen', ?)", Date.now());
      this.tellPhones(false);
    } else {
      const pc = this.pc();
      if (pc) this.send(pc, { t: "phones", list: this.online() });
    }
  }
}
