"""The PC's side of the relay: connects out, unlocks messages from paired phones, and locks the answers."""
import base64
import collections
import hashlib
import json
import os
import random
import re
import secrets
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from websockets.exceptions import ConnectionClosed
from websockets.protocol import State
from websockets.sync.client import connect

DAY = 86400
SCHEMA = """
create table if not exists phones (id integer primary key, name text, secret text unique, created real);
create table if not exists seen (hash text, n text, at real, reply text, primary key (hash, n));
"""


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Locks:
    """The keys for one phone, all made from the secret in its QR code or the one it chose when pairing."""

    def __init__(self, secret):
        raw = unb64(secret)
        if len(raw) != 32:
            raise ValueError("bad secret")

        def derive(use):
            return HKDF(hashes.SHA256(), 32, b"", b"switchboard " + use).derive(raw)  # an inner word of the lock, never shown. Changing it would cut off every paired phone
        self.token = b64(derive(b"relay token"))  # shown to the relay; says nothing about the other two
        self.hash = hashlib.sha256(self.token.encode()).hexdigest()
        self.to_pc, self.to_phone = AESGCM(derive(b"phone to pc")), AESGCM(derive(b"pc to phone"))

    @staticmethod
    def lock(key, data, raw=None):
        """raw: a piece of a file, sent as it is after the text, because writing it as text makes it a third bigger."""
        iv, text = secrets.token_bytes(12), json.dumps(data).encode()
        return b64(iv + key.encrypt(iv, text if raw is None else b"\x01" + len(text).to_bytes(4, "big") + text + raw, None))

    @staticmethod
    def unlock(key, box):
        raw = unb64(box)
        return json.loads(key.decrypt(raw[:12], raw[12:], None))


class Relay(threading.Thread):
    """act(name, body) runs an owner action; state() returns what the app shows.

    A paired device is the owner's phone, or one named agent such as Muse. That is decided on this PC when the
    pairing code is made, never by what the device says. An agent can only use agent_act(agent, name, body).
    """

    def __init__(self, log, secret, act, state, say, refused=Exception):
        super().__init__(daemon=True)
        self.log, self.secret, self.act, self.state, self.say, self.refused = log, secret, act, state, say, refused
        with log.lock:
            log.db.executescript(SCHEMA)
            if not any(r["name"] == "agent" for r in log.db.execute("pragma table_info(phones)")):
                log.db.execute("alter table phones add column agent text")
        self.agent_act = self.agent_call = None  # set by RAABTA: what an agent may do, and its next call
        self.pieces = None  # and gives the pieces of a file, for the owner's phone only
        self.flow = collections.deque()  # files on their way: one piece at a time, so that nothing else has to wait
        self.listening = set()  # agents' devices that are waiting for a call right now
        self.programs = {}  # which version of the line program an agent outside this PC has; from 2 on, one command finishes a call and waits for the next
        self.connected, self.problem = False, None
        self.pairing = None  # (locks, expiry, agent or None for a phone)
        self.alerts = None
        self.changed = threading.Event()  # the list of phones changed
        self.last_sent = {}

    # ---- settings
    def setting(self, name):
        rows = self.log._all("select value from settings where name=?", name)
        return rows[0]["value"] if rows else None

    def turn(self, on, url=None):
        if url:
            url = url.rstrip("/")
            if not re.fullmatch(r"https://[A-Za-z0-9.-]+|http://127\.0\.0\.1:\d+", url):
                raise ValueError("the relay address must start with https://")
        elif on and not self.setting("relay_url"):
            raise ValueError("give the relay address the first time")
        with self.log.lock:
            if url:
                self.log.db.execute("insert or replace into settings values ('relay_url', ?)", (url,))
            self.log.db.execute("insert or replace into settings values ('relay_on', ?)", ("1" if on else "0",))

    def status(self):
        return {"on": self.setting("relay_on") == "1", "url": self.setting("relay_url"), "connected": self.connected,
                "problem": self.problem, "phones": self.log._all("select id, name, agent from phones order by id")}

    # ---- pairing
    def new_pairing(self, agent=None):
        if not self.connected:
            raise ValueError("the relay is not connected")
        secret = b64(secrets.token_bytes(32))
        self.pairing = (Locks(secret), time.time() + 600, agent)
        self.changed.set()
        return f"{self.setting('relay_url')}/#pair={secret}"

    def unpair(self, phone_id):
        with self.log.lock:
            if not self.log.db.execute("delete from phones where id=?", (phone_id,)).rowcount:
                raise ValueError(f"there is no phone {phone_id}")
        self.changed.set()

    def phones(self):
        return {k.hash: k for k in (Locks(p["secret"]) for p in self.log._all("select secret from phones"))}

    def agents(self):
        """Which paired devices are agents: {hash: agent}."""
        return {Locks(p["secret"]).hash: p["agent"] for p in self.log._all("select secret, agent from phones where agent is not null")}

    def agent_status(self, agent):
        mine = [h for h, a in self.agents().items() if a == agent]
        return None if not mine else "ready" if self.connected and self.listening & set(mine) else "unplugged"

    # ---- the line
    def run(self):
        wait = 2
        while True:
            if self.setting("relay_on") != "1":
                time.sleep(1)
                wait = 2
                continue
            try:
                url = self.setting("relay_url").replace("http", "ws", 1) + "/pc"
                with connect(url, additional_headers={"Authorization": "Bearer " + self.secret}, open_timeout=10,
                             close_timeout=2, ping_interval=None, max_size=2**20) as ws:
                    self.connected, self.problem, wait = True, None, 2
                    self.say("relay connected")
                    self.serve(ws, url)
            except Exception as e:
                text = "the relay refused this PC's key" if "403" in str(e) else type(e).__name__
                if text != self.problem:
                    self.say(f"relay not connected: {text}")
                self.problem = text
            finally:
                self.connected = False
            time.sleep(wait * random.uniform(0.8, 1.2))
            wait = min(wait * 2, 60)

    def serve(self, ws, url):
        self.online, self.last_sent, self.listening = set(), {}, set()
        self.flow.clear()
        self.send_devices(ws, True)
        pinged = heard = time.time()
        while self.setting("relay_on") == "1" and self.setting("relay_url").replace("http", "ws", 1) + "/pc" == url:
            now = time.time()
            if now - heard > 90 or ws.state is not State.OPEN:
                raise ConnectionError("no answer")
            if now - pinged > 30:
                ws.send("ping")
                pinged = now
            if self.changed.is_set() or (self.pairing and self.pairing[1] < now):
                self.send_devices(ws)
            self.push(ws)
            self.send_piece(ws)
            try:
                raw = ws.recv(timeout=0.001 if self.flow else 0.7)
            except TimeoutError:
                continue
            except ConnectionClosed as e:
                raise ConnectionError(str(e.rcvd.code if e.rcvd else "lost")) from None
            heard = time.time()
            if raw != "pong":
                self.take(ws, json.loads(raw))

    def send_devices(self, ws, first=False):
        self.changed.clear()
        if self.pairing and self.pairing[1] < time.time():
            self.pairing = None
        items = [{"hash": h} for h in self.phones()]
        if self.pairing:
            items.append({"hash": self.pairing[0].hash, "until": int(self.pairing[1] * 1000)})
        ws.send(json.dumps({"t": "devices", "list": items, "first": first}))

    def push(self, ws):
        """Send the app's view to connected phones, only when it changed."""
        if not self.online:
            return
        agents = self.agents()
        for h in [h for h in self.listening if h in agents]:
            call = self.agent_call(agents[h])
            if call:
                self.listening.discard(h)  # it takes one call, then connects again
                locks = self.phones()[h]
                ws.send(json.dumps({"t": "to", "to": h, "box": locks.lock(locks.to_phone, {"call": call})}))
        if not self.online - set(agents):
            return
        state = json.dumps(self.state())
        for h, locks in self.phones().items():
            if h not in agents and h in self.online and self.last_sent.get(h) != state:
                ws.send(json.dumps({"t": "to", "to": h, "box": locks.lock(locks.to_phone, {"at": time.time(), "state": json.loads(state)})}))
                self.last_sent[h] = state

    def send_piece(self, ws):
        if not self.flow:
            return
        n, locks, about, pieces = self.flow.popleft()
        try:
            piece = next(pieces, None)
        except OSError:  # the file is gone; the phone asks again and hears why
            return
        if locks.hash not in self.online:
            return
        reply = {"re": n, "ok": True, "data": {**about, "part": piece[0]}, "more": True} if piece else {"re": n, "ok": True, "data": about}
        ws.send(json.dumps({"t": "to", "to": locks.hash, "box": locks.lock(locks.to_phone, reply, piece and piece[1])}))
        if piece:
            self.flow.append((n, locks, about, pieces))

    def take(self, ws, m):
        if m["t"] == "phones":
            self.online = set(m["list"])
            self.listening &= self.online
            self.last_sent = {}  # someone connected or left: a reopened app needs the view again, even if nothing changed
        elif m["t"] == "msg":
            pairing = self.pairing if self.pairing and self.pairing[0].hash == m["from"] and self.pairing[1] > time.time() else None
            locks = pairing[0] if pairing else self.phones().get(m["from"])
            if locks:
                try:
                    q = locks.unlock(locks.to_pc, m["box"])
                    reply = self.pair(q) if pairing else self.start_file(locks, q) if q["path"] == "file" and (q.get("body") or {}).get("count") and locks.hash not in self.agents() else self.command(locks.hash, q)
                    if reply:
                        ws.send(json.dumps({"t": "to", "to": locks.hash, "box": locks.lock(locks.to_phone, reply)}))
                except (InvalidTag, ValueError, KeyError, TypeError):
                    self.say("relay: ignored a message that could not be unlocked")
                if pairing:
                    self.last_sent = {}
            if m.get("q") is not None:  # done with it: the relay may delete its waiting copy
                ws.send(json.dumps({"t": "ack", "q": m["q"]}))

    def start_file(self, locks, q):
        """The phone asks for some pieces of a file; they follow by themselves."""
        n = str(q["n"])[:64]
        if any(f[0] == n for f in self.flow):  # it asked twice, and they are already coming
            return None
        try:
            about, pieces = self.pieces(q["body"])
        except (self.refused, OSError) as e:
            return {"re": n, "ok": False, "error": str(e) if isinstance(e, self.refused) else "that file can't be read right now"}
        if about.get("wait"):
            return {"re": n, "ok": True, "data": about}
        self.flow.append((n, locks, about, iter(pieces)))

    def pair(self, q):
        body = q["body"]
        phone = Locks(body["secret"])
        if q["path"] != "pair" or phone.hash == self.pairing[0].hash:
            raise ValueError
        name = str(body.get("name") or "Phone")[:60]
        with self.log.lock:
            agent = self.pairing[2]
            if agent:  # one line per agent: a new one replaces the old
                name = agent.capitalize()
                self.log.db.execute("delete from phones where agent=?", (agent,))
            self.log.db.execute("insert or ignore into phones (name, secret, created, agent) values (?,?,?,?)", (name, body["secret"], time.time(), agent))
        self.pairing = None  # the QR code works once
        self.changed.set()
        self.say(f"relay: paired {name}")
        return {"re": q["n"], "ok": True, "data": {}}

    def command(self, h, q):
        """Run one request from a phone or an agent. A repeat gets the first answer again and is not run twice."""
        agent = self.agents().get(h)
        if agent and q["path"] == "listen":
            self.listening.add(h)
            self.programs[agent] = int((q.get("body") or {}).get("version") or 1)
            self.log.listens(agent)
            return {"re": str(q["n"])[:64], "ok": True, "data": {}}
        look = not agent and q["path"] in ("today", "thumbs", "file", "watch", "search", "changes")  # only shows something, so a repeat may run again and nothing large is kept
        n, at, now = str(q["n"])[:64], float(q["at"]), time.time()
        old = self.log._all("select reply from seen where hash=? and n=?", h, n)
        if old:
            return json.loads(old[0]["reply"])
        if not now - DAY < at < now + 300:  # older repeats are refused here, so the list below can be cleaned up
            return {"re": n, "ok": False, "error": "this message is too old, or the phone's clock is wrong"}
        try:
            reply = {"re": n, "ok": True, "data": self.agent_act(agent, q["path"], q.get("body") or {}) if agent else self.alerts.command(h, q["path"], q.get("body") or {})
                     if self.alerts and q["path"].startswith("alerts_") else self.act(q["path"], q.get("body") or {})}
        except (self.refused, KeyError, ValueError, TypeError) as e:
            reply = {"re": n, "ok": False, "error": str(e)}
        if look:
            return reply
        with self.log.lock:
            self.log.db.execute("insert into seen values (?,?,?,?)", (h, n, now, json.dumps(reply)))
            self.log.db.execute("delete from seen where at<?", (now - DAY - 600,))
        return reply
