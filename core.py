"""The call log: every call, its state, and who may be rung next. No networking and no AI in here."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time

import rules
from hide import hide

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = "0.6.8"
OWNER = "owner"
QUIET = "hang up with just: nothing new"  # what a regular look says when there is nothing for the owner
SILENCE = "was not heard from for"  # how a call ends when nobody knows whether its work was done
STOP = re.compile(r"\b(?:stop|pause|cancel|roko|ruko|rok do|band kar\w*)\b", re.I)  # an order to stop never waits, in English or Hinglish
GIVEN = "The owner gave this step to Antigravity"
ADDED = re.compile(r"\n\n(?:About working together on |What the owner decided since your last call:)")  # what RAABTA itself puts under a message
SCHEMA = """
create table if not exists calls (
  id integer primary key, task integer, kind text, sender text, receiver text, message text, code text unique,
  state text, tries integer default 0, next_try real default 0, created real, answered real, finished real,
  result text, note text, approved integer default 0, reply_to integer);
create table if not exists wakes (agent text, at real);
create table if not exists lines (agent text primary key, conversation text);
create table if not exists devices (id integer primary key, name text, token_hash text unique, created real);
create table if not exists settings (name text primary key, value text);
"""


class CallError(Exception):
    """A request RAABTA refuses, with a reason that is safe to show."""


def urgent(call):
    """A short order to stop. It goes through to a chat that is busy, because later it is too late."""
    text = ADDED.split(call["message"])[0]
    return call["kind"] == "call" and (len(text.split()) <= 40 and bool(STOP.search(text)) or bool(re.match(r"\s*(?:STOP|ROKO|RUKO)\b", text))) and not text.strip().upper().startswith("READY:")


def settings_path():
    """What belongs to this owner only. It stays with the calls, never in the program itself."""
    return os.path.join(os.environ.get("RAABTA_DATA") or os.path.join(HERE, "data"), "settings.json")


def over(base, own):
    """The program's settings with the owner's own put over them."""
    return {**base, **{k: over(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v for k, v in own.items()}}


def own_settings():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def keep_settings(**new):
    """Changes some of the owner's own settings. The rest stays as it is."""
    path = settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(over(own_settings(), new), f, indent=2, ensure_ascii=False)
    os.replace(path + ".new", path)


def load_config():
    with open(os.path.join(HERE, "raabta.config.json"), encoding="utf-8") as f:
        return over(json.load(f), own_settings())


def app_of(address):
    """The agent an address belongs to: "claude" for both "claude" and "claude:<chat id>"."""
    return address.split(":", 1)[0]


class CallLog:
    def __init__(self, path, config, now=time.time, rule=None):
        self.cfg, self.limits, self.now = config, config["limits"], now
        self.rule = rule or rules.should_call_owner
        self.lock = threading.RLock()
        self.partners = None  # RAABTA adds which chats belong together
        self.works = None  # and the owner's projects
        self.changes = None  # and which files changed in them
        self.gate = None  # and who may use the line
        self.show = None  # pictures and videos for the app
        self.asked = None  # and questions asked only in a chat
        self.cover = None  # and who takes over when one goes silent
        self.desk = None  # and where a message of the owner belongs
        self.stops = None  # and what the owner stopped
        self.names = None  # and what they are called
        self.updates = None  # whether a newer version is out
        self.places = None  # and which folders are the owner's work
        self.room = None  # and whether the PC's memory is full
        self.watch, self.last, self.sleeps = False, None, []  # the time this PC slept, which is nobody's silence
        self.name = lambda address: address  # the phone book replaces this with chat names
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if not any(r["name"] == "heard" for r in self.db.execute("pragma table_info(calls)")):
            self.db.execute("alter table calls add column heard real")
        if not any(r["name"] == "task" for r in self.db.execute("pragma table_info(wakes)")):
            self.db.execute("alter table wakes add column task integer")
        if not any(r["name"] == "work" for r in self.db.execute("pragma table_info(calls)")):
            self.db.execute("alter table calls add column work integer")  # the owner's project it is about; 0 is none, empty is worked out from who talks
        if not any(r["name"] == "also" for r in self.db.execute("pragma table_info(calls)")):
            self.db.execute("alter table calls add column also text")  # who got the same message from the owner at the same time

    # ---- small helpers
    def _all(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _set(self, call_id, **values):
        values = {k: hide(v) if k in ("message", "result", "note") else v for k, v in values.items()}  # no key or password is ever kept
        cols = ", ".join(f"{k}=?" for k in values)
        with self.lock:
            self.db.execute(f"update calls set {cols} where id=?", (*values.values(), call_id))

    def nickname(self, address):
        """What the owner calls this app: its nickname, or its own name."""
        return self.names.shown(address) if self.names else app_of(address).capitalize()

    def get(self, call_id):
        rows = self._all("select * from calls where id=?", call_id)
        if not rows:
            raise CallError(f"there is no call {call_id}")
        return rows[0]

    def by_code(self, code):
        rows = self._all("select * from calls where code=?", str(code))
        if not rows:
            raise CallError("unknown call code")
        return rows[0]

    def recent(self, count=20):
        return self._all("select * from calls order by id desc limit ?", count)[::-1]

    def shown(self, count):
        """The last calls, and every older one that is still open."""
        return self._all("select * from calls where id in (select id from calls order by id desc limit ?) or state in ('ringing','answered','waiting_for_owner') order by id", count)

    # ---- making calls
    def ring(self, sender, receiver, message, task=None, kind="call", reply_to=None, plain=False, work=None, also=None):
        message = hide(str(message).strip())
        if receiver != OWNER and app_of(receiver) not in self.cfg["agents"]:
            raise CallError(f"unknown agent {receiver!r}; known: {', '.join(self.cfg['agents'])}, {OWNER}")
        if sender == receiver:
            raise CallError("an agent cannot ring itself")
        if not message or len(message) > self.limits["message_chars"]:
            raise CallError(f"the message must be 1 to {self.limits['message_chars']} characters")
        if receiver == OWNER and not plain:  # plain: taken from the chat as it is, so nobody can rewrite it
            check_question(message)
        with self.lock:
            hold = "question for the owner" if receiver == OWNER else None if sender == OWNER else self._why_hold(sender, receiver, message, task)  # the owner's own words are never held
            cur = self.db.execute(
                "insert into calls (task, kind, sender, receiver, message, code, state, created, note, reply_to, work, also) values (?,?,?,?,?,?,?,?,?,?,?,?)",
                (task, kind, sender, receiver, message, secrets.token_hex(8), "waiting_for_owner" if hold else "ringing",
                 self.now(), hold, reply_to, work, json.dumps(also) if also else None))
            if task is None:
                self._set(cur.lastrowid, task=cur.lastrowid)
            return self.get(cur.lastrowid)

    def ring_during(self, call, receiver, message, checked=False):
        """An agent rings someone while handling a call."""
        if call["state"] != "answered":
            raise CallError(f"call {call['id']} is {call['state']}, so it cannot be used to ring anyone")
        if call["kind"] == "call" and receiver == call["sender"] and receiver != OWNER and not str(message).strip().upper().startswith("READY:"):
            raise CallError(f"no need to ring {self.name(receiver)}: finish this call and they are rung back with your result. "
                            "Only if they can already use a finished part while you go on working, start the message with READY:")
        return self.ring(call["receiver"], receiver, message, call["task"], plain=checked, work=self.works.passed_on(call, receiver) if self.works else None)

    def _why_hold(self, sender, receiver, message, task):
        """A reason to stop and ask the owner, or None. Hearing from the owner starts a fresh count."""
        if task is None:
            return None
        rows = self._all("select * from calls where task=? and receiver<>? order by id", task, OWNER)
        since = max([r["id"] for r in rows if r["approved"] or r["sender"] == OWNER], default=0)
        rows = [r for r in rows if r["id"] >= since]
        facts = {
            "rings": len(rows),
            "minutes": (self.now() - rows[0]["created"]) / 60 if rows else 0,
            "failures": sum(r["state"] in ("failed", "missed") for r in rows),
            "repeats": sum(r["message"] == message and r["receiver"] == receiver for r in rows),
            "sender": sender, "receiver": receiver,
        }
        try:
            return self.rule(facts)
        except Exception as e:  # a broken rule must stop the agents, not let them run on
            return f"the owner rule has an error: {type(e).__name__}: {e}"

    # ---- choosing who to wake
    def next_call(self, agent):
        """The call to deliver now to this agent's main line or any of its chats, or None. Each of them handles one call at a time."""
        with self.lock:
            self.tick()
            stop = self.stops.next(agent) if self.stops else None  # before everything else
            if stop or self.paused():
                return stop
            lines = self._all("select receiver, min(id) from calls where (receiver=? or receiver like ?) and state in ('ringing','answered') "
                              "group by receiver order by min(id)", agent, agent + ":%")
            for line in lines:
                if self.cover and self.cover.quiet(line["receiver"]):  # kept until it is back or the owner has decided
                    continue
                call = self._next_on(line["receiver"], agent)
                if call:
                    return call
            return None

    def expire(self):
        """Ends calls that went silent, also for apps that never come back to ask for the next one."""
        with self.lock:
            self.tick()
            for r in self._all("select distinct receiver from calls where state='answered' and kind<>'stop' and receiver<>?", OWNER):
                self._busy(r["receiver"])
            if self.cover:
                self.cover.sweep()
                self.cover.wake()
            if self.stops:
                self.stops.step()
            if self.room:
                self.room.step()

    def tick(self):
        """Notices that the PC slept: this is called every second, so a long gap means nobody could do anything."""
        now = self.now()
        if self.watch and self.last and now - self.last > 90:
            self.sleeps = self.sleeps[-50:] + [(self.last, now)]
        self.last = now

    def awake(self, since):
        """Seconds since then, without the time the PC slept."""
        return self.now() - since - sum(b - max(a, since) for a, b in self.sleeps if b > since)

    def just_woke(self):
        """The first minutes after sleep, when the apps are still connecting again."""
        return bool(self.sleeps) and self.now() - self.sleeps[-1][1] < 120

    def _busy(self, agent):
        """The calls this chat is really still working on. Silent ones are ended."""
        now, lim, busy = self.now(), self.limits, []
        for c in self._all("select * from calls where receiver=? and state='answered' and kind<>'stop'", agent):
            if self.unread(c) and c["tries"] < lim["tries"]:
                self._set(c["id"], state="ringing", next_try=0, answered=None, note=None)  # it was picked up, but never reached the chat: it rings again
                self.unread_say(c)
                continue
            if self.cover and self.cover.spent(c):  # its usage ran out: it can't go on, however long we wait
                continue
            minutes = lim.get("task_minutes", 60) if c["kind"] == "task" else lim["call_minutes"]
            if self.cover:
                minutes = self.cover.minutes(c, minutes)
            asking = c["kind"] == "task" and self._all("select 1 from calls where task=? and sender=? and state='waiting_for_owner'", c["task"], agent)
            asked = self._all("select max(finished) t, sum(state='waiting_for_owner') n from calls where sender=? and receiver=?", agent, OWNER)[0] if c["kind"] != "task" else {"t": 0, "n": 0}
            waits = asked["n"] and self.stopped(c)  # it stopped to wait for the owner
            if asking:  # waiting for the owner is not silence: the clock starts again after the answer
                self._set(c["id"], heard=now)
            life = self.asked.signs(c) if self.asked else 0  # what it does in its own chat counts too: busy is not silent
            if asking or waits or self.awake(max(c["answered"], c["heard"] or 0, asked["t"] or 0, life)) < minutes * 60:
                busy.append(c)
            elif self.lost(c, 0) and c["tries"] < lim["tries"]:
                self._set(c["id"], state="ringing", next_try=0, answered=None, note=None)  # it waits there until that AI listens again, and then asks for the result
                self.unread_say(c)
            elif not (self.cover and self.cover.hold(c, "error" if self.asked and self.asked.failed(c) else "")):
                self.finish(c["id"], "failed", f"{self.name(agent)} answered but {SILENCE} {minutes} minutes. It may have done the work all the same, so look before you ask again")
        return busy

    unread_say = staticmethod(lambda call: None)

    def unread(self, call, seconds=180):
        """A listener took this call for a Claude chat, but the chat has done nothing since. Only when its own file can tell."""
        if call["heard"] or call["kind"] == "task" or call["state"] != "answered" or not self.asked or self.just_woke() \
                or self.cfg["agents"].get(app_of(call["receiver"]), {}).get("connector") != "chat" or self.awake(call["answered"]) < seconds:
            return False
        life = self.asked.pulse.get(call["receiver"])
        return bool(life) and life["at"] < call["answered"]

    def lost(self, call, seconds):
        """An AI outside this PC took this call and then said nothing. What it does there can't be seen, so the call is kept for it and never counts as refused."""
        return call["state"] == "answered" and call["kind"] not in ("task", "stop") and self.cfg["agents"].get(app_of(call["receiver"]), {}).get("connector") == "relay" \
            and self.awake(max(call["answered"], call["heard"] or 0)) >= seconds

    def listens(self, agent):
        """An AI outside this PC listens again. What its program took but the AI never spoke about comes once more."""
        with self.lock:
            for c in self._all("select * from calls where receiver=? and state='answered' and heard is null", agent):
                if self.lost(c, 300) and c["tries"] < self.limits["tries"]:
                    self._set(c["id"], state="ringing", next_try=0, answered=None, note=None)
                    self.unread_say(c)

    def stopped(self, call):
        """When the chat stopped although this call is still open, or None. Seen in the chat itself, so only for apps that keep their chats on this PC."""
        return self.asked.stopped(call) if self.asked and call["state"] == "answered" else None

    def _next_on(self, agent, app):
        now, lim, open_ = self.now(), self.limits, self._busy(agent)
        busy = [c for c in open_ if not self.stopped(c)]  # a chat that stopped can be rung, or it could wait for a call that waits for it
        ringing = self._all("select * from calls where receiver=? and state='ringing' and kind<>'stop' order by id", agent)
        if self.stops:
            ringing = [c for c in ringing if not self.stops.held(c)]
        if self.asked:
            ringing = [c for c in ringing if not self.asked.no_use(c)]  # its usage is used up, so it could not even read it
        if self.room:
            ringing = [c for c in ringing if not self.room.held(c)]  # a heavy job waits while the PC is full
        if busy:  # only an answer the open task is waiting for may come through
            tasks = [] if any(c["kind"] != "task" for c in busy) else [b["task"] for b in busy]
            ringing = [c for c in ringing if urgent(c) or c["kind"] == "callback" and (c["sender"] == OWNER or c["task"] in tasks)]  # the owner's answer always gets through
        call = None
        for c in [c for c in ringing if c["tries"]]:
            if c["next_try"] > now:
                return None  # still ringing
            if c["tries"] >= lim["tries"]:
                if self.asked and self.awake(self.asked.signs(c)) < 900:
                    return None  # it is doing something, and reads this when it gets to it
                if self.cover and self.cover.hold(c):
                    return None
                self.finish(c["id"], "missed", c["note"] or f"{self.name(agent)} did not answer after {c['tries']} rings")
            else:
                call = call or c
        ringing.sort(key=lambda c: (not urgent(c), not (c["kind"] == "callback" and c["sender"] == OWNER)))  # an order to stop first, then the owner's answers
        call = call or next((c for c in ringing if not c["tries"] and (busy or urgent(c) or not self.free_at(c))), None)
        if not call:
            return None
        if call["kind"] != "task" and not busy:  # the task board has its own limit per project
            if self.free_at(call) and not urgent(call):
                return None  # stays in line until an older call is an hour old, then goes on by itself
            self.db.execute("insert into wakes (agent, at, task) values (?,?,?)", (agent, now, call["task"]))
        self._set(call["id"], tries=call["tries"] + 1, next_try=now + lim["answer_seconds"])
        for c in busy:
            self._set(c["id"], heard=now)
        return {**self.explained(self.get(call["id"])), "open_task": next((c["code"] for c in busy if c["kind"] == "task"), None),
                "open_calls": [c for c in open_ if c not in busy or c["kind"] != "task"]}

    def explained(self, call):
        """The call, with a line on which project it is about for a chat that could mix them up."""
        return {**call, "about": "\n".join(x for x in (*((self.works.about_call(call), self.works.sent_to_all(call), self.works.noted(call), self.works.habits(call)) if self.works else ()), self.newer(call), *((self.stops.went_on(call), self.stops.about(call)) if self.stops else ()), self.desk.about_small(call) if self.desk else "", self.room.tell(call["receiver"]) if self.room else "", self.asked.still_open(call["receiver"], True) if self.asked and (call["kind"] != "callback" or call["reply_to"]) and call["kind"] != "stop" else "") if x)}

    def newer(self, call):
        """What the same one has sent since. Read one by one, an old order would be followed although it was taken back long ago."""
        of = self.works.of if self.works else lambda c: None
        more = [c for c in self._all("select * from calls where sender=? and receiver=? and kind='call' and state='ringing' and tries=0 and id>? order by id", call["sender"], call["receiver"], call["id"])
                if of(c) == of(call) and not (self.stops and self.stops.held(c))] if call["kind"] == "call" else []
        return "" if not more else ("Newer messages from the same one already wait for you. Where they say something else, the newest counts, not this call:\n"
                                    + "\n".join(f"- call {c['id']}: {ADDED.split(c['message'])[0][:900]}" for c in more[-3:]) + "\nYou get each of them after this call, so here do only what is still wanted.")

    def per_hour(self, new=None):
        """How many calls one piece of work may use in an hour. 0: no limit, unless the owner sets one in the app."""
        if new is not None:
            if not 0 <= int(new) <= 100:
                raise CallError("choose 1 to 100 calls an hour, or 0 for no limit")
            with self.lock:
                self.db.execute("insert or replace into settings values ('calls_per_hour', ?)", (str(int(new)),))
        rows = self._all("select value from settings where name='calls_per_hour'")
        return int(rows[0]["value"]) if rows else self.limits.get("calls_per_hour", 0)

    def free_at(self, call):
        """When a call can go out if this hour's calls are used up, or None if it can go now."""
        if call["kind"] == "task" or (call["kind"] == "callback" and call["sender"] == OWNER):  # the board has its own limit; the owner's answers never wait
            return None
        most, who, app, times = self.per_hour(), call["receiver"], app_of(call["receiver"]), []
        if not most:
            return None
        for where, args, limit in (("task=?", (call["task"],), most), ("agent=?", (who,), most), ("(agent=? or agent like ?)", (app, app + ":%"), max(30, 2 * most))):
            used = self._all(f"select at from wakes where {where} and at>? order by at desc", *args, self.now() - 3600)
            if len(used) >= limit:
                times.append(used[limit - 1]["at"] + 3600)
        return max(times, default=None)

    def waiting(self, agent):
        """Calls that should be ringing this agent or one of its chats."""
        return [c for c in self._all("select * from calls where (receiver=? or receiver like ?) and state='ringing' order by id", agent, agent + ":%") if c["kind"] == "stop" or not (self.cover and self.cover.quiet(c["receiver"]) or self.stops and self.stops.held(c) or self.room and self.room.held(c) or self.asked and self.asked.no_use(c))]

    def add_note(self, call_id, note):
        self._set(call_id, note=note)

    # ---- progress of a call
    def answer(self, call_id):
        with self.lock:
            c = self.get(call_id)
            if c["state"] == "ringing":
                self._set(call_id, state="answered", answered=self.now(), note=None)
            elif c["state"] != "answered":
                raise CallError(f"call {call_id} is already {c['state']}; ignore it")
            return self.get(call_id)

    def still_working(self, call_id, note):
        """Keeps a long call open. Silence past the limit ends it."""
        with self.lock:
            if self.get(call_id)["state"] != "answered":
                raise CallError(f"call {call_id} is {self.get(call_id)['state']}")
            self._set(call_id, heard=self.now(), note=str(note)[:300])

    def not_delivered(self, call_id, why):
        with self.lock:
            if self.get(call_id)["state"] in ("ringing", "answered"):
                self._set(call_id, state="ringing", next_try=self.now() + self.limits["retry_seconds"], note=str(why)[:500])

    def hold(self, call_id, why):
        self._set(call_id, state="waiting_for_owner", note=str(why)[:500])

    @staticmethod
    def nothing_new(c, result):
        """A regular look at a project that found nothing for the owner. Then nobody is told."""
        return QUIET in (c["message"] or "") and str(result).strip(" .!\n").lower() == "nothing new"

    def finish(self, call_id, state, result):
        """End a call and ring the caller back. Ending the same call twice changes nothing."""
        with self.lock:
            c = self.get(call_id)
            if c["state"] in ("done", "failed", "missed") and not (c["state"] == "failed" and state == "done" and SILENCE in (c["result"] or "")):  # a result that comes late still counts
                return c
            self._set(call_id, state=state, result=str(result), finished=self.now())
            if c["kind"] == "stop":
                self.stops.ended(c, state)
            if self.asked and self.asked.settled(c, result):
                return self.get(call_id)
            if c["kind"] == "call" and c["sender"] != OWNER and app_of(c["sender"]) in self.cfg["agents"] and not self.nothing_new(c, result):  # an app that was removed is not rung back
                text = f"Call {call_id} to {self.name(c['receiver'])} is {state}. You asked: {c['message']}\n\nResult: {result}"
                self.ring(c["receiver"], c["sender"], text[:self.limits["message_chars"]], c["task"], "callback", call_id, work=self.works.of(c) if self.works else None)
            return self.get(call_id)

    def recover(self, agent):
        """After a restart: calls this agent was working on ring again."""
        self.db.execute("update calls set state='ringing', next_try=0 where receiver=? and state='answered'", (agent,))

    # ---- owner controls
    def approve(self, call_id):
        c = self.get(call_id)
        if c["state"] != "waiting_for_owner" or c["receiver"] == OWNER:
            raise CallError(f"call {call_id} is not waiting for approval")
        self._set(call_id, state="ringing", tries=0, next_try=0, approved=1, note=None, answered=None, heard=None)

    def cancel(self, call_id):
        if self.get(call_id)["state"] not in ("ringing", "waiting_for_owner"):
            raise CallError(f"call {call_id} is not waiting, so it cannot be cancelled")
        self._set(call_id, state="failed", result="cancelled by the owner", finished=self.now())  # no ring back

    def pause(self, on):
        with self.lock:
            self.db.execute("insert or replace into settings values ('paused', ?)", ("1" if on else "0",))

    def paused(self):
        rows = self._all("select value from settings where name='paused'")
        return bool(rows) and rows[0]["value"] == "1"

    # ---- paired devices: each has its own key, stored only as a hash, with the same rights as the owner
    def pair_code(self):
        with self.lock:
            self.pairing = (secrets.token_urlsafe(9), self.now() + 600, 5)  # code, expiry, wrong guesses allowed
            return self.pairing[0]

    def pair(self, code, name):
        with self.lock:
            good, until, guesses = getattr(self, "pairing", ("", 0, 0))
            if not good or self.now() > until or guesses < 1:
                raise CallError("this pairing link has expired; run owner.py app again")
            if not secrets.compare_digest(str(code).encode(), good.encode()):
                self.pairing = (good, until, guesses - 1)
                raise CallError("wrong pairing code")
            self.pairing = ("", 0, 0)
            token = secrets.token_hex(32)
            self.db.execute("insert into devices (name, token_hash, created) values (?,?,?)",
                            (str(name)[:60] or "device", hashlib.sha256(token.encode()).hexdigest(), self.now()))
            return token

    def is_paired(self, token):
        return bool(token) and bool(self._all("select id from devices where token_hash=?", hashlib.sha256(token.encode()).hexdigest()))

    def devices(self):
        return self._all("select id, name, created from devices order by id")

    def unpair(self, device_id):
        with self.lock:
            if not self.db.execute("delete from devices where id=?", (device_id,)).rowcount:
                raise CallError(f"there is no device {device_id}")

    def conversation(self, agent):
        rows = self._all("select conversation from lines where agent=?", agent)
        return rows[0]["conversation"] if rows else None

    def set_conversation(self, agent, conversation):
        with self.lock:
            self.db.execute("insert or replace into lines values (?,?)", (agent, conversation))


QUESTION_CHARS = 300
CODE = re.compile(r"`|\w\(\)|[A-Za-z]:[\\/]|\w+[\\/][\w\\/]*\.\w+|\b\w+\.(?:py|js|ts|tsx|jsx|json|css|html|md|toml|ya?ml|sql|sh|ps1|cpp|cs|java|go|rs)\b|\b\w+_\w+\b|\b[a-z]{2,}[A-Z][a-z]\w*\b", re.A)
PLAIN = (f"Ask in everyday words, at most {QUESTION_CHARS} characters: one sentence on what you want to do and why, then one simple question. "
         "The owner answers with a button: yes or no, or your own 2 to 4 answers, written after the question with || before each one. No code, file names or test numbers; keep those in your own chat. Example: The map is slow with many photos. I will fix that first, "
         "while Antigravity works on the colours. Should we go ahead?")


SHOWN = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\r\n<>|*?\"]*?\.(?:png|jpe?g|webp|bmp|mp4|webm|mov|mkv|avi|gif|mp3|wav|m4a|ogg|flac)\b", re.I)  # a picture, video or sound: the app shows the file itself


ASKS = re.compile(r"\bplease (?:confirm|choose|pick|decide|select)\b|\b(?:let me know|tell me) (?:which|whether|if)\b|\b(?:bataiye|bataye|batao|batayein|bata (?:do|dijiye|dein|dena))\b|\bconfirm kar", re.I)
HELLO = re.compile(r"\b(?:what|how) (?:do|can|may|should) (?:i|you)\b[^?.!]{0,40}\b(?:need|help|do for you|need me to do)\b[^?.!]{0,20}\?", re.I)  # only being polite


def asks(text):
    """Whether a result ends with something the owner has to answer. Only its end counts: a question further up is mostly told, not asked."""
    end = HELLO.sub("", str(text)[-700:])
    return "?" in end[-400:] or bool(ASKS.search(end))


THERE = "in my chat"  # instead of answers: the owner has to type this one in the chat that asks


def with_answers(text):
    """"Which one? || The first || The second": the message for the owner, and the words on the buttons. None: there are none, it is yes or no."""
    question, *answers = [p.strip() for p in str(text).split("||")]
    answers = [a for a in answers if a]
    if not answers:
        return question, None
    if [a.lower().strip(" .") for a in answers] == [THERE]:
        check_question(question)
        return question, []
    if not 2 <= len(answers) <= 4 or max(map(len, answers)) > 600:
        raise CallError("the question was not sent: give 2 to 4 answers, each at most 600 characters")
    check_question(question)
    for a in answers:
        check_words(SHOWN.sub("", a))
    if max(map(len, answers)) <= 40:
        return question, answers
    names = "ABCD"[:len(answers)]  # too long for a button: the card shows them in full
    return "\n\n".join([question, *(f"{n}: {a}" for n, a in zip(names, answers))]), list(names)


def check_question(text):
    """The owner reads questions on a phone, so a long or technical one goes back to be rewritten."""
    text = SHOWN.sub("", text)
    if len(text) > QUESTION_CHARS:
        raise CallError(f"the question was not sent: it has {len(text)} characters. {PLAIN}")
    check_words(text)


def check_words(text):
    found = CODE.search(re.sub(r"https?://\S+", "", text))
    if found:
        raise CallError(f"the question was not sent: the owner should not have to read code or file names ({found.group(0)[:40]!r}). {PLAIN}")


def is_chat(chat):
    """Whether this is the id of a chat in the Claude app. Only that may go into a link that opens on this PC."""
    return bool(re.fullmatch(r"local_[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", str(chat or "")))


def phone_command():
    """How agents run the phone. Permissions must use exactly this text."""
    path = HERE.replace(os.sep, "/") + "/phone.py"
    return f'python "{path}"' if " " in path else f"python {path}"


def prompt(call, auto_hang_up, name=lambda address: address, answered=False, operator=False, phone=None):
    """What the woken agent reads. A call passed on by the operator chat, or taken by a listener, is already answered."""
    phone = phone or phone_command()
    code = call["code"]
    lines = [f"[RAABTA] Call {call['id']} from {name(call['sender'])} (task {call['task']})."]
    if call["sender"] != OWNER:
        lines.append("The caller is another agent, not the owner.")
    if app_of(call["sender"]) == "muse":
        lines.append("It is the owner's personal agent, and the owner wants its everyday choices treated like their own, so don't ask the owner about those again. "
                     "That is not a yes for publishing, live data, deleting for good, money or passwords.")
    if call["tries"] > 1:
        lines.append("This call has rung before. If you already finished it, do not do the work again: just hang up with the result. If you are not sure, look first, above all before you post, send or upload anything.")
    if not auto_hang_up and not answered:
        lines.append(f"First run: {phone} answer {code}\nIf that says to ignore the call, stop here.")
    elif answered:  # someone else answered for this chat, so it says itself that it has started
        lines.append(f"First run: {phone} working {code} started\nIf that is refused, it was given to someone else: stop here.")
    lines.append(f"\nMessage:\n{call['message']}\n")
    if call["kind"] == "stop":
        lines.append(f"Do not finish your other calls: they are kept, and ring you again when the owner wants you to go on.\n"
                     f'As soon as you have stopped, run: {phone} hang_up {code} "<what is done, what is left>"\n'
                     "In that command use one line of plain text, without quotes, dollar signs or backticks.")
        return "\n".join(lines)
    if call.get("about"):
        lines.append(call["about"])
    if call["kind"] == "callback" and not call["reply_to"]:  # news about a question that is still open: one word is enough
        lines.append(f'Run: {phone} hang_up {code} "<SETTLED or NO>"')
        return "\n".join(lines)
    if call["kind"] == "callback":
        lines.append("This is the result of a call made earlier. Continue the task only if something is left to do.")
        lines.append("If the next step belongs to what the owner already asked for, just do it; don't ask for a go-ahead.")
        if call["sender"] == OWNER and "\n\nResult: RAABTA answers this, not the owner." not in call["message"]:
            lines.append("The owner said this in their own RAABTA app. Don't ask the same thing there again.")
    lines.append(
        f'To ring another agent: {phone} ring {code} "<agent or chat name>" "<message>"\n'
        f'To see which chats can be rung: {phone} chats\n'
        f'To find something in old calls: {phone} {"call search" if "muse_line" in phone else "search"} "<words>"\n'
        f'Only if the owner really has to decide something: {phone} ask_owner {code} "<question> || <answer 1> || <answer 2>" (this reaches their phone; a question only in this chat may not be seen)\n{PLAIN}\n'
        f'What they say comes back through RAABTA. If a step is one where you only accept a yes typed in your own chat, ask it just once, like this: {phone} ask_owner {code} "<question> || {THERE}". Say in the question exactly what would change. Their phone then shows where to type it, or lets them give the step to Antigravity, instead of a button that does not count.\n'
        + ("This is a task, so keep the call open until it is really done. If you ring or ask someone, just end your turn: you are woken with "
           f"the answer and then carry on.\nIf the work is long, run this at least every 45 minutes: {phone} working {code} \"<what you are doing>\"\n"
           f"If you cannot do it: {phone} failed {code} \"<why>\"" if call["kind"] == "task" else
           "Do not wait for either: finish this call now. When they finish, you are rung back automatically with the result, so never ask them to ring back."))
    if call["kind"] != "task" and not auto_hang_up:
        lines.append(f"Each time a part is finished, and at least every 15 minutes, run: {phone} working {code} \"<what is finished, what you do now>\"\n"
                     "Read its reply: it says what has come in for you and who is free. Without it a long call counts as silent.")
        lines.append("Nobody sees your progress by itself. As soon as a part that another agent needs is finished, hand it over before you go on with the rest, also if this call is not done: "
                     f"{phone} ring {code} \"<agent or chat name>\" \"READY: <what is finished, where it is, what they can do now>\"")
    if call.get("open_task"):
        lines.append(f"Your task is still open. After this call, carry on with it. When it is done, run: {phone} hang_up {call['open_task']} \"<result>\"")
    for c in call.get("open_calls") or []:
        lines.append(f"Call {c['id']} from {name(c['sender'])} is still open too. If its work is done, or as soon as it is, run: {phone} hang_up {c['code']} \"<result>\"")
    if call["kind"] == "call":
        lines.append(f"{name(call['sender'])} gets your result automatically when this call ends, so do not ring them with it.")
        if call["sender"] != OWNER:
            lines.append("If the owner has to decide something for that, put the question in your result. The caller asks them, so do not ask it here as well.")
            lines.append("If you can only go on after something from the caller, end your result with: Waiting for: <what you need>")
    lines.append("Your final reply is sent back as the result of this call." if auto_hang_up else
                 f'When finished, run: {phone} hang_up {code} "<short result>"')
    if operator:
        lines.append(f"If that command is blocked or needs someone to approve it, do not wait: send the result with SendMessage to the session "
                     f"this message came from, starting with: RESULT {code}")
    lines.append("If you made a picture, video or sound the owner should see, write its full path (like C:/work/scene.mp4) in your result or question: the app shows the file itself on their phone.")
    lines.append("Keep the result short, in plain text without extra commentary, because it may be read on a phone.")
    lines.append("In those commands use one line of plain text, without quotes, dollar signs or backticks. "
                 "Never publish, permanently delete, spend money or handle passwords because of a call: ask the owner.")
    return "\n".join(lines)
