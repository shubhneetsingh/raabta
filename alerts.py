"""Phone alerts. The PC sends them straight to the phone's own notification service, locked so that service cannot read them."""
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

from relay_client import AESGCM, HKDF, b64, hashes, unb64
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from core import OWNER, CallLog, app_of
from cover import silent, why

SHORT = 180  # seconds: a talk between two AIs that took less is no finished work
FINAL = ("done", "failed", "missed")
# Only the browsers' own notification services: a phone must not be able to make this PC contact anything else.
SERVICE = re.compile(r"https://(fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|[a-z0-9-]+\.push\.apple\.com|[a-z0-9.-]+\.notify\.windows\.com)/[!-~]{1,900}")
SCHEMA = """
create table if not exists alert_phones (hash text primary key, endpoint text, p256dh text, auth text);
create table if not exists alerted (key text primary key);
"""


def due(calls, shown=lambda address: app_of(address).capitalize()):
    """(key, text) for every moment worth an alert. Texts never contain a message, a question or a result."""
    out, tasks = [], {}
    for c in calls:
        tasks.setdefault(c["task"], []).append(c)
        if silent(c):
            who, reason = shown(c["receiver"]), why(c)[0]
            if reason != "usage":  # that is said once for the whole app, with the time it is back
                out.append((f"wait {c['id']} {int(c['next_try'] or 0)}", f"{who} stopped because of an error" if reason == "error" else f"{who} still isn't connected, and a call waits" if reason == "line"
                            else f"{who} went quiet in the middle of its work" if c["answered"] else f"{who} didn't answer a call"))
        elif c["state"] == "waiting_for_owner":
            who = shown(c["sender"])  # the app only: a chat's name can say too much on a lock screen
            out.append((f"wait {c['id']}", f"{who} has a question for you" if c["receiver"] == OWNER else
                        f"A new {app_of(c['receiver']).capitalize()} chat needs a click on your PC" if ":new-" in c["receiver"] else f"A call from {who} needs your OK"))
    for task, group in tasks.items():
        if any(c["kind"] in ("task", "stop") for c in group):
            continue  # the task board says when a whole list is done, and a stop has its own alert
        if all(c["state"] in FINAL for c in group):  # the whole task went quiet, not just one of its calls
            last = max(group, key=lambda c: (c["finished"] or 0, c["id"]))
            if last["result"] in ("cancelled by the owner", "picked up") or str(last["result"]).startswith("given to ") or last["receiver"] == OWNER:
                continue
            first = group[0]
            if last is first and CallLog.nothing_new(first, last["result"]):
                continue
            if first["sender"] != OWNER and last["state"] == "done" and max((c["finished"] - c["answered"] for c in group if c["kind"] == "call" and c["answered"] and c["finished"]), default=0) < SHORT:
                continue  # two AIs only told each other something
            who = shown(first["receiver"] if first["sender"] == OWNER else first["sender"])
            out.append((f"end {task} {last['id']}", f"{who} finished" if last["state"] == "done" else f"{who} could not finish"))
    return out


def public_bytes(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def encrypt(text, p256dh, auth, mine=None, salt=None):
    """Lock a text for one phone (the web push standard, RFC 8291)."""
    mine, salt = mine or ec.generate_private_key(ec.SECP256R1()), salt or secrets.token_bytes(16)
    theirs, me = unb64(p256dh), public_bytes(mine)
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))

    def derive(size, salt, info, secret):
        return HKDF(hashes.SHA256(), size, salt, info).derive(secret)
    first = derive(32, unb64(auth), b"WebPush: info\0" + theirs + me, shared)
    key, nonce = derive(16, salt, b"Content-Encoding: aes128gcm\0", first), derive(12, salt, b"Content-Encoding: nonce\0", first)
    return salt + (4096).to_bytes(4, "big") + bytes([len(me)]) + me + AESGCM(key).encrypt(nonce, text.encode() + b"\x02", None)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def post(url, headers, body):
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, body, headers), timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


class Alerts(threading.Thread):
    def __init__(self, log, relay, key_path, say, post=post):
        super().__init__(daemon=True)
        self.log, self.relay, self.say, self.post = log, relay, say, post
        with log.lock:
            log.db.executescript(SCHEMA)
        if not os.path.exists(key_path):
            with open(key_path, "wb") as f:
                f.write(ec.generate_private_key(ec.SECP256R1()).private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        with open(key_path, "rb") as f:
            self.key = serialization.load_pem_private_key(f.read(), None)
        self.hello = []  # phones that just switched alerts on
        self.look(first=not relay.setting("alerts_started"))
        with log.lock:
            log.db.execute("insert or replace into settings values ('alerts_started', '1')")

    # ---- requests from a phone
    def command(self, phone, path, body):
        if path == "alerts_key":
            return {"key": b64(public_bytes(self.key))}
        with self.log.lock:
            if path == "alerts_off":
                self.log.db.execute("delete from alert_phones where hash=?", (phone,))
            elif path == "alerts_on":
                endpoint, p256dh, auth = body["endpoint"], body["keys"]["p256dh"], body["keys"]["auth"]
                if not SERVICE.fullmatch(endpoint) or len(unb64(auth)) != 16:
                    raise ValueError("this browser's notification service is not supported")
                ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh))  # refuses a bad key now, not later
                self.log.db.execute("insert or replace into alert_phones values (?,?,?,?)", (phone, endpoint, p256dh, auth))
                if body.get("hello"):
                    self.hello.append(phone)
            else:
                raise ValueError("unknown request")
        return {"ok": True}

    # ---- noticing and sending
    unplugged = staticmethod(lambda agent: False)  # RAABTA says whether nobody has listened for an agent for a while

    def lines(self):
        """An agent's line is down while a call waits for it. Said once for each call that is stuck at the front."""
        out = []
        for c in self.log._all("select * from calls where state='ringing' and tries=0 and kind<>'stop'"):
            if self.log.stops and self.log.stops.held(c):
                continue
            at = self.log.free_at(c)
            if at:
                out.append((f"limit {c['id']}", f"This hour's calls are used up. Your AIs go on by themselves at {time.strftime('%H:%M', time.localtime(at))}"))
                break
        for c in self.log._all("select * from calls where state='failed' and result like 'Not delivered%' and finished>?", self.log.now() - 900):
            out.append((f"held back {c['id']}", f"{self.log.nickname(c['receiver'])} did not get a call. Open the app to see why"))  # or the chat stands still and nobody knows
        for d in self.log._all("select id from devices where created>?", self.log.now() - 900):  # any program of this Windows user could do that, so the owner hears of it
            out.append((f"browser {d['id']}", "A browser on your PC was signed in to RAABTA"))
        for agent in self.log.cfg["agents"]:
            waiting = [c for c in self.log.waiting(agent) if self.log.awake(c["created"]) > 300]
            if waiting and not self.log.paused() and not self.log.just_woke() and self.unplugged(agent) and self.log.awake(self.active(agent)) > 300:
                out.append((f"line {agent} {waiting[0]['id']}", f"{self.log.nickname(agent)} is not listening and a call is waiting"))
        return out

    def active(self, agent):
        """When an AI last did anything on its line. One that works through its calls one by one doesn't listen in between."""
        return self.log._all("select max(max(coalesce(answered,0), coalesce(heard,0), case when state='done' then finished else 0 end)) t from calls where receiver=? or receiver like ?", agent, agent + ":%")[0]["t"] or 0

    def look(self, first=False):
        """New alerts since the last look. Each is remembered, so it is sent once, even after a restart."""
        with self.log.lock:  # one moment in time: a call that ends and rings back is never seen half done
            old = {r["key"] for r in self.log._all("select key from alerted")}
            new = [(k, text) for k, text in due(self.log.recent(300), self.log.nickname) + (self.log.board.due() if getattr(self.log, "board", None) else []) + (self.log.apps.due() if getattr(self.log, "apps", None) else []) + (self.log.gate.due() if getattr(self.log, "gate", None) else []) + (self.log.asked.due() if getattr(self.log, "asked", None) else []) + (self.log.stops.due() if self.log.stops else []) + (self.log.room.due() if self.log.room else []) + [a for x in ("chatter", "morning", "desk") if getattr(self.log, x, None) for a in getattr(self.log, x).due()] + self.lines() if k not in old]
            self.log.db.executemany("insert into alerted values (?)", [(k,) for k, _ in new])
        return [] if first else new

    def run(self):
        while True:
            time.sleep(1)
            try:
                self.step()
            except Exception as e:  # alerts must never stop the phone line
                self.say(f"alerts: {type(e).__name__}: {e}")
                time.sleep(30)

    def step(self):
        new = self.look()
        hello, self.hello = self.hello, []
        if self.relay.setting("relay_on") != "1":
            return
        for phone in hello:
            self.send(phone, "Alerts are on", "hello")
        for key, text in new:
            for phone in [r["hash"] for r in self.log._all("select hash from alert_phones")]:
                self.send(phone, text, key)

    def send(self, phone, text, tag):
        rows = self.log._all("select * from alert_phones where hash=?", phone)
        if not rows or phone not in self.relay.phones():  # removed phones get nothing
            with self.log.lock:
                self.log.db.execute("delete from alert_phones where hash=?", (phone,))
            return
        p = rows[0]
        origin = "/".join(p["endpoint"].split("/")[:3])
        for wait in (0, 3, 10):
            time.sleep(wait)
            try:
                status = self.post(p["endpoint"], {
                    "Authorization": f"vapid t={self.sign(origin)}, k={b64(public_bytes(self.key))}", "TTL": "86400",
                    "Urgency": "high", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                }, encrypt(json.dumps({"text": text, "tag": tag}), p["p256dh"], p["auth"]))
            except OSError as e:
                status = type(e).__name__
            if status in (404, 410):  # alerts were switched off on the phone itself
                with self.log.lock:
                    self.log.db.execute("delete from alert_phones where hash=?", (phone,))
            if isinstance(status, int) and status < 500 and status != 429:
                break
        self.say(f"alert sent: {text}" if status in (200, 201, 202, 204) else f"alert not sent: {status}")

    def sign(self, origin):
        """Proves to the notification service that alerts come from this PC. Names the relay, not the owner."""
        head = {"typ": "JWT", "alg": "ES256"}
        body = {"aud": origin, "exp": int(time.time()) + 43200, "sub": self.relay.setting("relay_url")}
        text = ".".join(b64(json.dumps(x).encode()) for x in (head, body))
        r, s = decode_dss_signature(self.key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        return text + "." + b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
