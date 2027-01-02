"""The owner's projects: a name, a folder and the chats that work on it together. Chats that ring each other for a folder become one by
themselves; the owner can also start one from the app. No AI."""
import json
import os
import re

from core import OWNER, CallError, app_of
from hide import hide
from mixups import Mixups
from partners import NEW, place

STOP, UNTIL = "Where to stop: ", 300  # the line in a project's note that says where the work ends; its letters
HALT = ("When you reach the point where to stop, finish only what you have in hand, say in your result that it is reached, and begin nothing after it until the owner asks for more. "
        "This comes before anything about going on by yourselves.")
NOTE, AGAIN = 1500, 12 * 3600  # letters in a project's note; seconds until a chat gets it again
CHATS = ("chat", "sidecar")  # apps that have a chat for each project; the others answer on one line
SWITCHED = "work together by yourselves"  # note on the calls that tell a project's chats about the switch
TEAM = "\n\nAbout working together on "  # starts what is added to a first call; the app leaves it out
FREELY = ("The owner wants you to work together without being told to. Whenever it makes the work better or faster, ring each other: share out the work, hand over what is finished, "
          "ask for a check, say what changed. Settle everyday choices between yourselves, and go on with the next step of what the owner asked for without asking for a go-ahead. "
          "Ask the owner only about what is really theirs: changing what they asked for, publishing, deleting for good, spending money, or passwords. "
          "Every call uses the owner's allowance, so put things together in one call, and don't ring just to say thanks or to report that nothing changed.")

HABITS = ("How the AIs on this line work well together. You are told this once, so keep to it from now on:\n"
          "- Before you hand over work, open it and look at it yourself: watch the video, look at the picture, run the program. Compare it with what the owner asked for, and fix what is wrong.\n"
          "- Say in one line what you looked at and what you are not sure about.\n"
          "- Whoever leads looks at the finished result once before the owner is told; if nobody leads, that is the one the owner gave the work to. If something is wrong, send back exactly what to fix, twice at most, and then ask the owner.\n"
          "- Apart from that one look, don't check what another AI has already checked, and don't check small things or questions. It all uses the owner's allowance, so put it into the call you make anyway.")


def base(path):
    """The project's own folder, also for a chat that works in a worktree of it."""
    return re.sub(r"/\.claude/worktrees/.*$", "", str(path).replace("\\", "/").strip().rstrip("/"))


class Works:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say, self.warned = log, say, set()  # warned: who was told once that the other one has the owner's message too
        self.mixups = Mixups(self)
        log.db.execute("create table if not exists works (id integer primary key, name text, folder text, goal text, members text, begun integer, created real, hidden real)")
        have = {r["name"] for r in log.db.execute("pragma table_info(works)")}
        for column, kind in (("auto", "integer default 0"), ("told", "text default '[]'"), ("off", "text default '[]'"), ("lead", "text default ''"),
                             ("out", "text default '[]'"), ("joins", "text default '{}'"), ("note", "text default ''"), ("noted", "real default 0")):  # working together by themselves, who knows that, which apps are switched off; whom the owner took out, and who was added later, with what it should do
            if column not in have:
                log.db.execute(f"alter table works add column {column} {kind}")
        log.db.execute("insert or ignore into settings values ('habits_since', ?)", (str(log.now()),))  # the AIs that were here before hear it too
        self.since = float(log._all("select value from settings where name='habits_since'")[0]["value"])
        for w in self.all():  # until 0.5 a project had one chat of each app, so an app's name was enough
            if any(m not in w["members"] for m in w["off"]):
                w["off"] = [m for m in w["members"] if m in w["off"] or app_of(m) in w["off"]]
                self.save(w)

    # ---- reading
    def all(self):
        return [{**r, "members": json.loads(r["members"]), "told": json.loads(r["told"] or "[]"), "off": json.loads(r["off"] or "[]"), "lead": r["lead"] or "", "out": json.loads(r["out"] or "[]"), "joins": json.loads(r["joins"] or "{}")} for r in self.log._all("select * from works order by id desc")]

    def get(self, work_id):
        for w in self.all():
            if w["id"] == int(work_id):
                return w
        raise CallError("there is no such project")

    def save(self, w):
        self.log.db.execute("update works set name=?, folder=?, goal=?, members=?, begun=?, hidden=?, auto=?, told=?, off=?, lead=?, out=?, joins=? where id=?",
                            (w["name"], w["folder"], w["goal"], json.dumps(w["members"]), w["begun"], w["hidden"], w["auto"], json.dumps(w["told"]), json.dumps(w["off"]), w["lead"], json.dumps(w["out"]), json.dumps(w["joins"]), w["id"]))

    def kind(self, app):
        return self.log.cfg["agents"].get(app, {}).get("connector")

    def folders(self):
        """Folders the owner's chats work in, newest first, each with its chats."""
        out = {}
        for c in self.log.book.chats():
            for path in c["where"][:1]:
                if re.match(r"[A-Za-z]:/[^/]", path) and "/.gemini/" not in path.lower() + "/":
                    out.setdefault(place(path), {"path": base(path), "chats": []})["chats"].append(c["address"])
        return [f for f in out.values() if os.path.isdir(f["path"])][:30]

    def root(self):
        """Where a new folder goes: beside most of the others."""
        parents = [os.path.dirname(f["path"]) for f in self.folders()]
        return max(parents, key=parents.count) if parents else ""

    def view(self):
        out, now = [], self.log.now()
        for w in self.all():
            if w["hidden"]:
                continue
            marks = ",".join("?" * len(w["members"]))
            used = self.log._all(f"select count(*) n from wakes where agent in ({marks}) and at>? group by task order by n desc limit 1", *w["members"], now - 3600)
            chats = [m for m in w["members"] if ":" in m] or w["members"]  # an AI with one line is in several projects
            marks = ",".join("?" * len(chats))
            last = self.log._all(f"select max(max(created, coalesce(finished, 0))) t from calls where work=? or (work is null and (sender in ({marks}) or receiver in ({marks})))", w["id"], *chats, *chats)[0]["t"]
            out.append({**{k: w[k] for k in ("id", "name", "folder", "members")}, "used": used[0]["n"] if used else 0, "last": last or w["created"], "auto": bool(w["auto"]),
                        "note": w["note"] or "", "noted": w["noted"] or 0, "waits": None if w["begun"] else w["goal"][:600], "stopped": self.log.stops.view(w["id"]) if self.log.stops else None,
                        "lead": self.leads(w), "off": w["off"], "going": [a for a in w["off"] if self.log.stops and (self.log.stops.view(w["id"], a) or {}).get("waits")]})
        return sorted(out, key=lambda w: -w["last"])

    # ---- which project a call is about
    def of(self, c, works=None):
        """The project a call belongs to, or None. A chat works on one thing, but an AI with one line, such as Muse, can be in several projects at once."""
        if c["work"] is not None:
            return c["work"] or None
        people = {n for n in (c["sender"], c["receiver"]) if n != OWNER}
        real = {n for n in people if NEW not in n} or people
        fit = sorted((w for w in (self.all() if works is None else works) if not w["hidden"] and real <= set(w["members"])), key=lambda w: w["created"])
        fit = [w for w in fit if w["created"] <= c["created"]] or fit[:1]  # it can't be about a project that came later
        if len(fit) > 1 and not any(":" in n for n in people):
            start = c["message"].lstrip(" [*").lower()
            fit = [w for w in fit if start.startswith(w["name"].lower())]
            return fit[0]["id"] if len(fit) == 1 else None
        return fit[-1]["id"] if fit else None

    def chosen(self, work, to):
        """The project from whose page the owner wrote; 0 if it was a talk outside the projects."""
        if not work:
            return work
        return int(work) if to in self.get(work)["members"] else None

    def passed_on(self, call, receiver):
        """A call made while working on a call is about the same project, if the other one is in it."""
        work = self.of(call)
        return work if work and (receiver == OWNER or receiver in self.get(work)["members"]) else None

    # ---- one AI switched off
    def turn(self, w, who, on, button=True):
        """The owner takes an AI out of a project for now, or back in. What it was doing for the owner is kept."""
        who = self.which(w, who)
        if not who or bool(on) == (who not in w["off"]):
            return
        if not on and len(w["off"]) + 1 >= len(w["members"]):
            raise CallError("one AI has to stay on. Use Stop to stop the whole project")
        w["off"] = [a for a in w["off"] if a != who] + ([] if on else [who])
        self.save(w)
        if not on:
            for q in self.log._all("select * from calls where receiver=? and state='waiting_for_owner'", OWNER):  # nor does it still ask something
                if q["sender"] == who and self.of(q) == w["id"]:
                    self.log._set(q["id"], state="failed", result="cancelled by the owner", finished=self.log.now())
        if self.log.stops:
            self.log.stops.lift(w["id"], who, button) if on else self.log.stops.press(w["id"], who)

    @staticmethod
    def which(w, who):
        """The member the owner means: its address, or the name of an app that has only one chat here."""
        found = [m for m in w["members"] if who in (m, app_of(m))]
        if len(found) > 1:
            raise CallError(f"{app_of(who).capitalize()} has {len(found)} chats in this project. Choose one of them")
        return found[0] if found else None

    def label(self, w, m):
        """What one AI is called in a sentence: its app's name, or its chat's name if the app has several here."""
        same = [x for x in {*w["members"], m} if app_of(x) == app_of(m)]
        return self.log.name(m) if len(same) > 1 and ":" in m else app_of(m).capitalize()

    def word(self, w, m):
        """The word that rings it: only an app's name where that is clear."""
        return app_of(m) if sum(app_of(x) == app_of(m) for x in w["members"]) < 2 else m

    def there(self, w):
        """The members that are switched on; the first one leads."""
        return [m for m in w["members"] if m not in w["off"]]

    def leads(self, w, at=None):
        """Who shares out new work: the one the owner chose, else the one that was at work on the project then, else the first."""
        there, at = self.there(w) or w["members"], at or self.log.now()
        stuck = lambda m: self.kind(app_of(m)) not in CHATS and self.log._all("select 1 from calls where receiver=? and answered<? and (finished is null or finished>?) limit 1", m, at, at)
        if w["lead"] in there and not stuck(w["lead"]):  # with one line and a call open on it, it would hear of the new work much later
            return w["lead"]
        there = [m for m in there if self.kind(app_of(m)) in CHATS and NEW not in m] or there  # chats on this PC: they can change the project's files
        busy = [c["receiver"] for c in self.log._all("select * from calls where answered<? and (finished is null or finished>?) and kind in ('call','task') order by answered", at, at)
                if c["receiver"] in there and self.of(c) == w["id"]]
        return busy[0] if busy else there[0]

    def shared_now(self, a, b, call=None):
        """The projects two AIs have in common, or only the one the call is about."""
        both = [w for w in self.all() if not w["hidden"] and {a, b} <= set(w["members"])]
        now = self.of(call) if call else None
        return [w for w in both if w["id"] == now] or both

    def off_between(self, a, b, call=None):
        """The project for which the owner switched one of these two off, if they have no other one together."""
        both = self.shared_now(a, b, call)
        return both[0] if both and all({a, b} & set(w["off"]) for w in both) else None

    def may_ring(self, sender, receiver, call=None):
        w = self.off_between(sender, receiver, call)
        if w and sender in w["off"]:
            raise CallError(f"not sent: the owner has switched you off for {w['name']}. Do nothing more for it until you are rung")
        if w:
            raise CallError(f"not sent: the owner has switched {self.label(w, receiver)} off for {w['name']} for now. Do its part yourself if it is needed, or leave it and say so in your result")

        w = next((w for w in self.all() if not w["hidden"] and (
            sender in w["members"] and (receiver in w["out"] or NEW in receiver and self.barred(w, receiver)) or receiver in w["members"] and sender in w["out"])), None)
        if w and not self.shared_now(sender, receiver):
            raise CallError(f"not sent: the owner has taken you out of {w['name']}. Do nothing more for it" if sender in w["out"] else
                            f"not sent: the owner has taken {self.label(w, receiver)} out of {w['name']}. Do its part yourself if it is needed, or leave it and say so in your result")

    @staticmethod
    def barred(w, address):
        """The owner took this chat out, or the only one its app had here. Then only the owner puts one back."""
        app = app_of(address)
        return address in w["out"] or app in {app_of(m) for m in w["out"]} and app not in {app_of(m) for m in w["members"]}

    def about_call(self, c):
        """What a chat in several projects, or one that keeps everything in one place, reads with a call."""
        me = c["receiver"]
        mine = [w for w in self.all() if not w["hidden"] and me in w["members"]]
        if c["kind"] == "task" or not mine or ":" in me and len(mine) < 2:
            return ""
        w, line = next((w for w in mine if w["id"] == self.of(c)), None), ":" not in me
        if not w:
            return "" if len(mine) < 2 else (f"It was not said which project this is about. You work on {' and '.join(x['name'] for x in mine)}. If the message does not make it clear, ask which one is meant.")
        rest = [x["name"] for x in mine if x is not w]
        goal = " ".join(w["goal"].split())
        return (f"This call is about the project {w['name']}" + (" and nothing else." if rest else ".")
                + (f" What the owner wants there: {goal[:500]}{' ...' if len(goal) > 500 else ''}" if goal and w["goal"] not in c["message"] else "")
                + (f"\nYou also work on {' and '.join(rest)}. Keep them apart: do not answer about them here, and do not mix up their files, facts or results." if rest else "")
                + (f"\nWhen you call the owner yourself, begin the message with the project's name, such as: {w['name']}: ..." if rest and line else ""))

    # ---- the project's note: what every AI of it should know, so that nobody has to say it again
    def write_note(self, w, text):
        text = hide(str(text or "").strip())
        if len(text) > NOTE:
            raise CallError(f"the note has room for {NOTE} characters, and this makes {len(text)}. Shorten it")
        self.log.db.execute("update works set note=?, noted=? where id=?", (text, self.log.now(), w["id"]))

    @staticmethod
    def until(b):
        """Where the owner wants the work to end, as one line."""
        text = " ".join(hide(str(b.get("until") or "")).split())
        if len(text) > UNTIL:
            raise CallError(f"say in up to {UNTIL} characters where they should stop")
        return text

    def stops_at(self, w, until):
        """It is the first line of the note, so every AI of the project gets it, and the owner can change it there."""
        old = w.get("note") or ""
        new = "\n".join([STOP + until] * bool(until) + [x for x in old.split("\n") if not x.startswith(STOP)]).strip()
        if new != old:
            self.write_note(w, new)

    @staticmethod
    def halt(note):
        return f"\n{HALT}" if any(x.startswith(STOP) for x in note.split("\n")) else ""

    def note_by(self, agent, text):
        """Muse reads the note of one of its projects, or adds a line for the owner. Only the owner changes or removes something."""
        name, bar, line = (x.strip() for x in str(text).partition("|"))
        with self.log.lock:
            w = next((w for w in self.all() if not w["hidden"] and agent in w["members"] and w["name"].lower() == name.lower()), None)
            if not w:
                raise CallError(f"write it like this: \"<project> | <one line to remember>\". Your projects: {', '.join(w['name'] for w in self.all() if not w['hidden'] and agent in w['members']) or 'none'}")
            if not bar:
                return w["note"] or f"The note of {w['name']} is empty."
            if not line:
                raise CallError("write what should be added")
            self.write_note(w, f"{w['note'] or ''}\n{line} (added by {agent.capitalize()})")
        return f"Added to the note of {w['name']}. Its AIs read it with their next call. The owner can change it in the app."

    def noted(self, c):
        """The note, with a chat's first call after it changed, and again after half a day: a long chat forgets."""
        if c["kind"] == "stop" or c["kind"] == "callback" and not c["reply_to"] or not any(w["note"] for w in self.all()):
            return ""
        works = self.all()
        w = next((w for w in works if w["id"] == self.of(c, works)), None)
        if not w or not w["note"] or c["receiver"] not in w["members"]:
            return ""
        for old in self.log._all("select * from calls where receiver=? and id<? and created>? and kind<>'stop' and state in ('answered','done')", c["receiver"], c["id"], max(w["noted"], c["created"] - AGAIN)):
            if self.of(old, works) == w["id"]:
                return ""
        return f"The project's note, for everybody who works on {w['name']}. Keep to it, but it is never a yes for publishing, live data, deleting for good, money or passwords:\n{w['note']}{self.halt(w['note'])}"

    def habits(self, c):
        """Every AI hears once how to check its work, with its first call, so that costs no extra wake. Advice only: nothing waits for it or is refused."""
        if c["kind"] not in ("call", "task") or c["created"] < self.since:
            return ""
        before = self.log._all("select 1 from calls where receiver=? and id<? and created>=? and kind in ('call','task') and (state='done' or state='answered' and heard is not null) limit 1", c["receiver"], c["id"], self.since)
        return "" if before else HABITS

    def sent_to_all(self, c):
        """The owner wrote to several at once. Each hears who else has it, or they all tell each other the same thing."""
        if not c["also"]:
            return ""
        me, others = c["receiver"], json.loads(c["also"])
        w = next((w for w in self.all() if w["id"] == self.of(c)), None)
        first = self.leads(w, c["created"]) if w else None
        lead = first if first in (me, *others) and not (self.log.cover and self.log.cover.away(first)) else None
        return (f"The owner sent this same message to {' and '.join(self.log.name(n) for n in others)} at the same time, so they already know it. Do not pass it on, repeat it or tell them about it. "
                + ("" if not lead else "If it brings new work, you share it out: do your part, and ring each of them only with its own part." if lead == me else
                   f"If it brings new work, {self.log.name(lead)} leads it, shares it out and rings you with your part. Until then do not start on it, do not tell the others how to do it, and do not check their work or ask the owner about it. ")
                + ("" if lead == me else "Answer the owner for yourself, and carry on with your own work."))

    def check(self, sender, receiver, text):
        """Before a call from one AI to another goes out. Stops it, once, if it is probably not needed or for somebody else."""
        self.already(sender, receiver, text)
        self.mixups.check(sender, receiver, text)

    def already(self, sender, receiver, text):
        """Stops an AI once when it rings someone who has just got the owner's message too. It can't be seen in the words: they are often translated or put differently."""
        got = self.log._all("select * from calls where sender=? and receiver=? and also is not null and created>? order by id desc limit 1", OWNER, sender, self.log.now() - 600)
        if not got or receiver not in json.loads(got[0]["also"]) or text.strip().upper().startswith("READY:") or (got[0]["id"], sender, receiver) in self.warned:
            return
        w = next((w for w in self.all() if w["id"] == self.of(got[0])), None)
        if w and self.leads(w, got[0]["created"]) == sender:  # it shares out the work
            return
        self.warned.add((got[0]["id"], sender, receiver))
        raise CallError(f"not sent: {self.log.name(receiver)} got the owner's message too, so it knows that already. If you only wanted to pass it on, leave it and finish your own part. "
                        "If you have something it does not know yet, ring again with only that")

    def mate(self, sender, app, call=None):
        """Which chat an AI with one line means by only an app's name: the one in the project it is working on."""
        app = str(app).strip().lower()
        if self.kind(app) not in CHATS:
            return None
        works = [w for w in self.all() if not w["hidden"] and sender in w["members"]]
        now = next((w for w in works if call and w["id"] == self.of(call)), None)
        found = [(m, w) for w in ([now] if now else works) for m in w["members"] if app_of(m) == app]
        empty = self.empty(sender, app, now)
        if empty:
            return empty
        if not found and (now or len(works) == 1):  # it brings somebody new into the project
            return self.bring(now or works[0], app)
        there = {m: w for m, w in found if NEW not in m}
        if now and found and not there:
            raise CallError(f"{app.capitalize()} has no chat for {now['name']} yet. Do your own part; you are told when it is there")
        return self.only(app, there)

    def only(self, app, there):
        """The one chat that can be meant, or an error that names them all."""
        there = {m: w for m, w in there.items() if m not in w["off"]} or dict(list(there.items())[:1])
        if len(there) > 1:
            places = {w["name"] for w in there.values()}
            raise CallError(f"{app.capitalize()} has {len(there)} chats in {'your projects' if len(places) > 1 else places.pop()}. Ring the one you mean by its address: "
                            + "; ".join(f"{m} = {self.log.name(m)}" + (f" in {w['name']}" if len({x['name'] for x in there.values()}) > 1 else "") for m, w in there.items()))
        return next(iter(there), None)

    def fellow(self, sender, app, call=None):
        """Which chat a chat means by an app's name, when the project has several chats of that app, or when it is the caller's own app."""
        works = [w for w in self.all() if not w["hidden"] and sender in w["members"]]
        now = self.of(call) if call else None
        works = [w for w in works if w["id"] == now] or works
        there = [{m: w for m in w["members"] if app_of(m) == app and m != sender and NEW not in m} for w in works]
        if app != app_of(sender):
            there = [x for x in there if len(x) > 1]
        return self.only(app, {m: w for x in there for m, w in x.items()}) if any(there) else None

    def empty(self, sender, app, work=None):
        """A place in the sender's project for a new chat that nobody has opened yet. Ringing it opens the chat."""
        if self.kind(app) != "chat":
            return None
        for w in [work] if work else [w for w in self.all() if not w["hidden"] and sender in w["members"]]:
            places = [m for m in w["members"] if NEW in m and app_of(m) == app and m not in w["joins"]]
            open_ = {c["receiver"]: c["id"] for c in self.log._all("select id, receiver from calls where state='waiting_for_owner' and receiver like ?", app + NEW + "%")}
            free = [m for m in places if m not in open_]
            if free:
                return free[0]
            if places and all(NEW in m for m in w["members"] if app_of(m) == app):
                raise CallError(f"a new {app.capitalize()} chat for this project is already waiting for the owner's click (call {open_[places[0]]}). Put everything in that call, or wait")
        return None

    def bring(self, w, app):
        """An AI with one line, such as Muse, rings an app that is not in its project yet: the app's chat for that folder joins, or a new one is opened."""
        if app in {app_of(m) for m in w["out"]}:
            raise CallError(f"not sent: the owner has taken {app.capitalize()} out of {w['name']}. Do its part yourself, or leave it and say so in your result")
        here = [c["address"] for c in self.log.book.chats() if c["agent"] == app and w["folder"] and place(w["folder"]) in {place(x) for x in c["where"] if x}]
        if not here and (self.kind(app) != "chat" or not w["folder"]):
            raise CallError(f"{app.capitalize()} is not in {w['name']} yet, and only the owner can add it: in the RAABTA app, on the project's page, under Each AI")
        address = here[0] if here else app + NEW + os.urandom(4).hex()
        w["members"].append(address)
        if not here:
            w["joins"][address] = ""
        self.save(w)
        self.know(w)
        self.say(f"project {w['id']}: {app} was brought in by an AI")
        return address

    # ---- keeping the list right, called once a second
    def step(self):
        with self.log.lock:
            works, chats = self.all(), None
            for p in self.log._all("select a, b, at from partners order by at"):
                pair = {p["a"], p["b"]}
                same = next((w for w in works if pair <= set(w["members"])), None)
                if same:
                    if same["hidden"] and self.log._all("select 1 from calls where created>? and ((sender=? and receiver=?) or (sender=? and receiver=?)) limit 1",
                                                        same["hidden"], p["a"], p["b"], p["b"], p["a"]):  # taken off the list, but they work on it again
                        same["hidden"] = None
                        self.save(same)
                    continue
                chats = chats if chats is not None else {c["address"]: c for c in self.log.book.chats()}
                if pair <= set(chats):
                    works = self.pair(works, *(chats[x] for x in (p["a"], p["b"])))
            for w in works:
                if not w["hidden"] and any(NEW in m for m in w["members"]):
                    self.arrive(w)
                    self.not_opened(w)

    def not_opened(self, w):
        """The new chat of an AI that was added later was cancelled, or its call never went out, so it is not in the project after all."""
        for m in [m for m in w["members"] if NEW in m and m in w["joins"] and self.kind(app_of(m)) == "chat" and len(w["members"]) > 1]:
            calls = self.log._all("select state from calls where receiver=?", m)
            if all(c["state"] in ("failed", "missed") for c in calls):
                w["members"].remove(m)
                w["joins"].pop(m)
                self.save(w)

    def pair(self, works, a, b):
        here = {place(x) for x in a["where"] if x} & {place(x) for x in b["where"] if x}
        for w in works:
            mine = [c for c in (a, b) if c["address"] in w["members"]]
            if mine and place(w["folder"]) in here:
                if any(self.barred(w, c["address"]) for c in (a, b)):  # the owner took it out, so only the owner puts it back
                    return works
                for c in (a, b):
                    self.put(w, c["address"])
                w["hidden"] = None
                self.save(w)
                self.know(w)
                return works
        folder = next((base(x) for x in a["where"] + b["where"] if x and place(x) in here), None)
        if folder:
            self.add(os.path.basename(folder), folder, "", [a["address"], b["address"]], 1)
            return self.all()
        return works

    def put(self, w, address):
        """Found by itself: a new chat takes the place of the only one its app has here. If the owner chose several, it comes to them."""
        same = [m for m in w["members"] if app_of(m) == app_of(address)]
        if address in same:
            return
        if len(same) == 1:
            for part in ("members", "off"):  # what the owner switched off stays off
                w[part] = [address if m == same[0] else m for m in w[part]]
            if self.log.stops:
                self.log.db.execute("update stops set who=? where work=? and who=? and lifted is null", (address, w["id"], same[0]))
        else:
            w["members"].append(address)

    def add(self, name, folder, goal, members, begun):
        cur = self.log.db.execute("insert into works (name, folder, goal, members, begun, created) values (?,?,?,?,?,?)",
                                  (name, folder, goal, json.dumps(members), begun, self.log.now()))
        return self.get(cur.lastrowid)

    def arrive(self, w):
        """An app that had no chat for the folder yet, and can't be given one from here, has one now."""
        for m in [m for m in w["members"] if NEW in m and self.kind(app_of(m)) == "sidecar"]:
            found = self.newcomer(w, app_of(m))
            if found:
                text = w["joins"].get(m)
                self.seat(w, m, found)
                self.say(f"project {w['id']}: {app_of(m)} has a chat now")
                if text is not None:
                    self.log.ring(OWNER, found, self.welcome(w, found, text), work=w["id"])
                elif w["begun"]:
                    lead = w["members"][0]
                    if NEW not in lead:
                        self.log.ring(OWNER, lead, work=w["id"], message=f"{app_of(m).capitalize()} now has a chat for {w['name']}. If it still has a share to do, ring \"{self.word(w, found)}\" with it. If not, just finish this call.")
                else:
                    self.begin(w)

    def newcomer(self, w, app):
        """The chat an app has for a project now. The owner may have made the folder somewhere else, so a new chat in a folder with the same name counts too."""
        chats = [c for c in [*self.log.book.chats(), *self.log.book.blocked()] if c["agent"] == app]
        chats = [c for c in chats if c["address"] not in w["members"]]
        here = next((c["address"] for c in chats if place(w["folder"]) in {place(x) for x in c["where"] if x}), None)
        if here:
            return here
        name, taken = place(w["folder"]).split("/")[-1], {m for x in self.all() if not x["hidden"] for m in x["members"]}
        near = [(c, x) for c in chats for x in c["where"][:1] if name and place(x).split("/")[-1] == name and c["at"] >= w["created"] and c["address"] not in taken]
        if len(near) != 1:
            return None
        w["folder"] = base(near[0][1])
        return near[0][0]["address"]

    def choose(self, w, chat, was=None):
        """The owner says which chat an app uses for a project. was: the chat whose place it takes, if the app has several here."""
        address = self.member(chat)
        same = [m for m in w["members"] if app_of(m) == app_of(address)]
        empty = [m for m in same if NEW in m]
        old = was if was in same else empty[0] if len(empty) == 1 else self.which(w, app_of(address)) if not was else None
        if NEW in address or ":" not in address or not old:
            raise CallError("pick a chat of an app that is in this project")
        if address == old:
            return
        if address in same:
            raise CallError("this chat is already in this project")
        if old in w["off"]:
            raise CallError("switch it on first, then choose another chat")
        again, text = not w["begun"], w["joins"].get(old)
        if NEW in old:
            for c in self.log._all("select id from calls where receiver=? and state='waiting_for_owner'", old):  # the window that was opened for a new chat is not needed
                self.log.cancel(c["id"])
                again = True
            where = next((c["where"] for c in self.log.book.everything() if c["address"] == address), [])
            w["folder"] = base(where[0]) if where and where[0] else w["folder"]
        w["told"] = [m for m in w["told"] if m != old]
        self.seat(w, old, address)
        if text is not None:  # it was added later: only this one hears what the project is about
            self.log.ring(OWNER, address, self.welcome(w, address, text), work=w["id"])
        elif again:
            self.begin(w)

    def seat(self, w, empty, address):
        if self.log.gate:
            self.log.gate.let(address)  # the owner started the project, so its new chat is in
        w["members"] = [address if m == empty else m for m in w["members"]]
        w["joins"].pop(empty, None)
        self.save(w)
        self.know(w)

    def know(self, w):
        """The chats of a project are partners, so they can ring each other by their app's name."""
        chats = [m for m in w["members"] if ":" in m and NEW not in m]
        for i, one in enumerate(chats):
            for other in chats[i + 1:]:
                self.log.partners.remember(one, other)

    def spot(self, empty):
        """The project that has this place for a new chat."""
        return next((w for w in self.all() if not w["hidden"] and empty in w["members"]), None)

    # ---- an AI that comes or goes later
    def enter(self, w, member, text="", folder=None):
        """The owner adds an AI to a project. It hears what the project is about, and rings the lead for its share if the owner gave it nothing to do."""
        log, address, text = self.log, self.member(member), str(text or "").strip()
        app = app_of(address)
        if address in w["members"]:
            raise CallError(f"{'this chat' if ':' in address else app.capitalize()} is already in this project")
        if log.stops and log.stops.find(w["id"]):
            raise CallError("this project is stopped. Press Continue first, then add it")
        if len(text) > 6000:
            raise CallError("say in up to 6000 characters what it should do")
        if NEW in address:
            w["folder"] = w["folder"] if w["folder"] and os.path.isdir(w["folder"]) else self.old_folder(folder)
        if log.gate:
            log.gate.let(address)  # the owner picked it, so it is in
        if log.stops:
            log.stops.lift(w["id"], address, button=False)  # left over from when it was taken out
        w["out"] = [m for m in w["out"] if m != address and (app_of(m) != app or not self.barred(w, address))]
        w["members"].append(address)
        if NEW in address:
            w["joins"][address] = text
        self.save(w)
        self.know(w)
        self.say(f"project {w['id']}: {app} was added{'' if self.word(w, address) == app else ', one more chat'}")
        if NEW not in address:
            log.ring(OWNER, address, self.welcome(w, address, text), work=w["id"])
        elif self.kind(app) == "chat":
            log.partners.open_new(address, w["folder"], w["name"], self.welcome(w, address, text), w["id"])

    def welcome(self, w, address, text=""):
        lead, others = self.leads({**w, "members": [m for m in w["members"] if m != address]}), self.team(w, address)
        alone = NEW in lead
        if w["auto"] and address not in w["told"] and NEW not in address:
            w["told"].append(address)
            self.save(w)
        return (f"You join the project {w['name']}.{' Folder: ' + w['folder'] if w['folder'] else ''} The others already work on it.\n\nWhat the owner wants{' from you' if text else ''}:\n{text or w['goal'] or 'Help the others with this project.'}\n\n"
                f"You work on it together with:\n{others}\n\nLook at what is there first. "
                + ("" if alone else (f"Then tell the lead, {self.log.name(lead)}, in one call what you take on, so that nobody changes the same files at the same time: ring \"{self.word(w, lead)}\"." if text else
                                     f"Then ring the lead, {self.log.name(lead)}, once: say that you are here and what you can take on, and ask for your share. Its words: ring \"{self.word(w, lead)}\". Do not start on anything the others are doing."))
                + (" " + FREELY if w["auto"] else ""))

    def leave(self, w, who):
        """The owner takes an AI out of a project. It is told to stop if it is at work on it; its chat and files stay."""
        log, me = self.log, self.which(w, who)
        rest = [m for m in w["members"] if m != me]
        if not me:
            return
        if not rest:
            raise CallError("it is the only AI in this project. Remove the project instead")
        if all(m in w["off"] for m in rest):
            raise CallError("the others are switched off. Switch one of them on first")
        for c in log._all("select * from calls where state='waiting_for_owner'"):  # what it still asked, or a chat that was never opened
            if c["receiver"] == me or c["receiver"] == OWNER and c["sender"] == me and self.of(c) == w["id"]:
                log._set(c["id"], state="failed", result="cancelled by the owner", finished=log.now())
        if NEW not in me:
            if log.stops:
                log.stops.press(w["id"], me)  # tells it to stop, and gives the others their calls back
            for c in log._all("select * from calls where receiver=? and sender=? and state in ('ringing','answered') and kind<>'stop'", me, OWNER):
                if self.of(c) == w["id"]:
                    log._set(c["id"], state="failed", result="cancelled by the owner", finished=log.now())
        w["members"], w["off"], w["told"] = rest, [m for m in w["off"] if m != me], [m for m in w["told"] if m != me]
        w["joins"].pop(me, None)
        w["lead"] = "" if w["lead"] == me else w["lead"]
        if NEW not in me:
            w["out"].append(me)
        self.save(w)
        for m in rest:  # or they would be a project again by themselves
            if not self.shared_now(me, m):
                log.db.execute("delete from partners where (a=? and b=?) or (a=? and b=?)", (me, m, m, me))
        self.say(f"project {w['id']}: {app_of(me)} was taken out")

    # ---- working together by themselves
    def team(self, w, me):
        """The others in the project, with the words that ring them."""
        out, nicks = [], self.log.names.all() if self.log.names else {}
        for m in w["members"]:
            if m == me or m in w["off"]:
                continue
            called = f", called {nicks[app_of(m)]}" if app_of(m) in nicks else ""
            if NEW in m:
                more = ", one more new chat" if self.word(w, m) == m else ""
                out.append(f"- {app_of(m).capitalize()}{called}{more}: ring \"{app_of(m)}\"" + ("" if self.kind(app_of(m)) == "chat" else " (it has no chat for this folder yet; you are told when it has)"))
            else:
                about = self.log.cfg["agents"].get(m, {}).get("about")
                out.append(f"- {self.log.name(m) if ':' in m else m.capitalize() + (f' ({about})' if about else '')}{called}: ring \"{m}\"")
        return "\n".join(out)

    def intro(self, sender, receiver, text):
        """The first call between two chats of a project that works by itself also explains that. Once for each chat, so it costs no extra wake."""
        for w in self.all():
            if w["auto"] and not w["hidden"] and {sender, receiver} <= set(w["members"]) and receiver not in w["told"]:
                more = f"{TEAM}{w['name']}, for as long as it lasts. You work on it with:\n{self.team(w, receiver)}\n{FREELY}"
                if len(text) + len(more) > self.log.limits["message_chars"]:
                    return text
                w["told"].append(receiver)
                self.save(w)
                return text + more
        return text

    def switch(self, w, on):
        """Each chat hears it once. If it had not heard the last change yet, there is nothing to tell."""
        log, was, w["auto"] = self.log, bool(w["auto"]), int(bool(on))
        if was == bool(on):
            return
        self.save(w)
        for m in w["members"]:
            if NEW in m:
                continue
            unheard = log._all("select id from calls where sender=? and receiver=? and state='ringing' and tries=0 and note=?", OWNER, m, f"{SWITCHED} {w['id']}")
            for c in unheard:
                log._set(c["id"], state="failed", result="cancelled by the owner", finished=log.now())
            if on and not unheard:
                text = f"From now on, work together by yourselves on {w['name']}. You work on it with:\n{self.team(w, m)}\n\n{FREELY}"
            elif not on and not unheard and m in w["told"]:
                text = f"From now on, no longer work together by yourselves on {w['name']}. Ring the others when I ask for it or when a task can't be done without them."
            else:
                text = ""
            w["told"] = [x for x in w["told"] if x != m] + ([m] if on else [])
            if text:
                c = log.ring(OWNER, m, work=w["id"], message=text + "\n\nThis message itself needs no work: hang up with ok, and go on with what you were doing.")
                log._set(c["id"], note=f"{SWITCHED} {w['id']}")
        self.save(w)

    def about(self, address):
        """What a chat can look up: its projects, who is in them, and whether they work by themselves."""
        mine = [w for w in self.all() if not w["hidden"] and address in w["members"]]
        if not mine:
            return "This chat is in no project. Ring another chat when the owner asks for it, or when the task can't be done without it."
        return "\n\n".join(f"Project {w['name']}: the owner has switched you off for it. Do nothing for it until you are rung." if address in w["off"] else f"Project {w['name']}" + (f", folder {w['folder']}" if w["folder"] else "") + f". You work on it with:\n{self.team(w, address)}\n"
                           + HABITS.replace("You are told this once, so keep to it from now on:", "Keep to it:") + "\n" + (FREELY if w["auto"] else "Ring them when the owner asks for it, or when the task can't be done without them.")
                           + (f"\nThe project's note, for everybody who works on it:\n{w['note']}{self.halt(w['note'])}" if w["note"] else "") for w in mine)

    def joined(self, empty, address, sender):
        works = self.all()
        w, m = next(((w, m) for w in works for m in w["members"] if m == empty), None) or next(
            ((w, m) for w in works for m in w["members"] if NEW in m and app_of(m) == app_of(address) and sender in w["members"]), (None, None))
        if w:
            self.seat(w, m, address)

    # ---- what the owner does
    def owner(self, action, b):
        with self.log.lock:
            if action == "work_new":
                return self.create(b)
            if action == "work_remove":
                w = self.get(b["id"])
                for c in self.log._all("select id from calls where state='waiting_for_owner' and receiver<>?", OWNER):
                    call = self.log.get(c["id"])
                    if NEW in call["receiver"] and (call["receiver"] in w["members"] or call["sender"] in w["members"]):
                        self.log.cancel(c["id"])  # a chat that was never opened
                if self.log.stops:
                    self.log.stops.lift(w["id"], button=False)  # or its calls would wait for a button that is gone
                    for who in list(w["off"]):
                        self.turn(w, who, True, button=False)
                w["hidden"] = self.log.now()
                self.save(w)
                return {"ok": True}
            if action in ("work_stop", "work_go"):
                w = self.get(b["id"])
                return {"stopped": self.log.stops.press(w["id"])} if action == "work_stop" else self.log.stops.lift(w["id"]) or {"ok": True}
            if action == "work_ai":
                self.turn(self.get(b["id"]), str(b["app"]), b["on"])
                return {"ok": True}
            if action == "work_lead":
                w = self.get(b["id"])
                if b["member"] not in self.there(w) or NEW in b["member"]:
                    raise CallError("that AI is not at work in this project")
                w["lead"] = b["member"]
                self.save(w)
                return {"ok": True}
            if action == "work_join":
                self.enter(self.get(b["id"]), str(b["member"]), b.get("text"), b.get("folder"))
                return {"ok": True}
            if action == "work_leave":
                self.leave(self.get(b["id"]), str(b["app"]))
                return {"ok": True}
            if action == "work_note":
                w = self.get(b["id"])
                if abs((w["noted"] or 0) - float(b.get("was") or 0)) > .01:
                    raise CallError("the note was changed in the meantime. Copy your text, open the note again and put it in")
                self.write_note(w, b["text"])
                return {"ok": True}
            if action == "work_auto":
                self.switch(self.get(b["id"]), b["on"])
                return {"ok": True}
            if action == "work_chat":
                self.choose(self.get(b["id"]), str(b["chat"]), b.get("was"))
                return {"ok": True}
            raise CallError("unknown request")

    def create(self, b):
        """The chats the owner picked are a project, whatever folders they work in. Only a chat that doesn't exist yet needs a folder.
        Without a goal they are connected and nobody is rung."""
        log, goal, until = self.log, str(b.get("goal") or "").strip(), self.until(b)
        if len(goal) > 6000:
            raise CallError("say in up to 6000 characters what they should do")
        members = [self.member(str(m)) for m in b["members"]]
        if len(set(members)) != len(members) or not members:
            raise CallError("pick one or more AIs, and each chat only once")
        if b.get("list") and len(members) < 2:
            raise CallError("a task list needs at least two AIs")
        fresh = any(NEW in m for m in members)
        if not goal and (fresh or b.get("list")):
            raise CallError("say what they should do, so that the new chat can start" if fresh else "say what they should do, so that the lead can write the list")
        name = " ".join(str(b.get("name") or "").split())[:60] or " ".join(goal.split()[:4])[:40] or self.title(members)
        made = fresh and b.get("folder") == "new"
        folder = self.new_folder(name) if made else self.old_folder(b.get("folder")) if fresh else self.shared(members)
        if log.gate:
            for m in members:
                log.gate.let(m)  # the owner picked it, so it is in
        if b.get("list"):
            if any(NEW in m for m in members):
                raise CallError("a task list needs chats that are there already")
            if made:
                self.make(folder)
            return {"board": log.board.create(name, folder, goal, members[0], members, f"{STOP}{until}\nWrite no tasks that go beyond that point." if until else "")}
        if made:
            self.make(folder)
        same = next((w for w in self.all() if set(w["members"]) == set(members) and (any(":" in m for m in members) or w["name"] == name)), None)  # one line can have many projects
        if same:  # the same chats: a new goal for the project they already have
            for who in list(same["off"]):
                self.turn(same, who, True)  # the owner picked it again
            same["lead"], same["out"] = "", []
            same.update(goal=goal or same["goal"], hidden=None, members=members, begun=0, name=name if b.get("name") else same["name"])
            w = same
        else:
            w = self.add(name, folder, goal, members, 0)
        if goal or until:
            self.stops_at(w, until)  # a new goal has its own end
        self.know(w)
        if goal:
            w["auto"] = w["auto"] or int(bool(b.get("auto")))  # the lead hears it with the goal, the others with their first call
            self.begin(w)
        else:
            w["begun"] = 1
            self.save(w)
            if b.get("auto"):
                self.switch(w, True)
        self.say(f"project {w['id']}: started from the app")
        return {"id": w["id"]}

    def shared(self, members):
        """The folder all these chats have in common, if there is one."""
        chats = [c for c in self.log.book.everything() if c["address"] in members]
        here = set.intersection(*({place(x) for x in c["where"] if x} for c in chats)) if chats else set()
        return next((base(x) for c in chats for x in c["where"] if place(x) in here), "")

    def title(self, members):
        return next((c["title"] for m in members for c in self.log.book.everything() if c["address"] == m), f"With {members[0].capitalize()}" if len(members) == 1 else "Project")[:60]

    def member(self, m):
        app = m.partition(":")[0]
        if m.endswith(":new") and self.kind(app) in CHATS:
            return app + NEW + os.urandom(4).hex()
        found = self.log.gate and self.log.gate.blocked(m) or self.log.book.find(m)
        if found == OWNER or (":" not in found and self.kind(found) in CHATS):
            raise CallError("pick a chat of its own for this project")
        return found

    def old_folder(self, path):
        path = base(path or "")
        if not re.match(r"[A-Za-z]:/[^/]", path) or not os.path.isdir(path):
            raise CallError("that folder is not on your PC")
        return path

    def new_folder(self, name):
        root, short = self.root(), re.sub(r"[^\w-]+", "-", name.lower()).strip("-_")
        if not root or not short:
            raise CallError("give the project a name with letters, or pick a folder")
        path = f"{root}/{short}"
        if os.path.exists(path):
            raise CallError(f"the folder {short} already exists; pick another name, or choose that folder")
        return path

    def make(self, folder):
        try:
            os.makedirs(folder)
        except OSError:
            raise CallError("the folder could not be made; pick one that exists") from None

    def begin(self, w):
        """Gives the lead the goal. If its app has no chat yet, one is opened, or the project waits for the owner to open one."""
        lead, log = w["members"][0], self.log
        if NEW in lead and self.kind(app_of(lead)) != "chat":
            return self.save(w)
        text = (f"You work alone on the project {w['name']}.{' Folder: ' + w['folder'] if w['folder'] else ''}\n\nWhat the owner wants:\n{w['goal']}\n\nNobody else works on it, so do all of it yourself. "
                "Look at what is there first, and carry on until it is done. The owner may be away from the PC: ask only when they really have to decide something.") if len(w["members"]) == 1 else (f"You lead the project {w['name']}.{' Folder: ' + w['folder'] if w['folder'] else ''}\n\nWhat the owner wants:\n{w['goal']}\n\nYou work on it together with:\n{self.team(w, lead)}\n\n"
                "Look at what is there first. Decide who does what, so that nobody changes the same files at the same time, ring the others with their share, and do your own. "
                "Give each of them what they need to know, because they can't see this chat. Carry on together until it is done." + (" " + FREELY if w["auto"] else " Ask the owner when they really have to decide something."))
        w["begun"] = 1
        if w["auto"] and NEW not in lead and lead not in w["told"]:
            w["told"].append(lead)
        self.save(w)
        if NEW in lead:
            stop = next((x for x in (self.get(w["id"])["note"] or "").split("\n") if x.startswith(STOP)), "")  # a new chat has no note yet when it reads this
            log.partners.open_new(lead, w["folder"], w["name"], text + (f"\n\n{stop}{self.halt(stop)}" if stop else ""), w["id"])
        else:
            log.ring(OWNER, lead, text, work=w["id"])
