"""Calls at a set time: the switchboard rings an AI of a project by itself, for example every day at nine. The owner sets them in the app, or asks Muse to.
With a check, such as "is this website up", the switchboard looks for itself and rings the AI only when something is wrong. No AI."""
import json
import re
import threading
import time

import checks
import when
from core import OWNER, CallError, app_of
from hide import hide

MOST = 10  # for each project
LATE = 600  # seconds: later than this, the PC was off or everything was paused, and the AI is told so
NEW = ":new-"
HOW = ('Write it like this: "every day 9:00 | claude in <project> | what it should do". To ring it only when something is wrong, add a check at the end: '
       '"every 30 minutes | claude in <project> | find out why and repair it | site https://example.com" or "every day 9:00 | ... | ... | file C:/backup.zip 24", which means changed in the last 24 hours. '
       'Also possible: "list", and "remove 3".')


class Plans:
    def __init__(self, log, say=lambda text: None, look=checks.look):
        self.log, self.say, self.look, self.looking = log, say, look, set()
        with log.lock:
            log.db.execute("""create table if not exists plans (id integer primary key, work int, who text, text text, rule text, test text, by text,
                next real, call int, trouble text, looked real, created real, gone real)""")

    def rows(self, work=None):
        return [{**r, "rule": json.loads(r["rule"]), "test": json.loads(r["test"]) if r["test"] else None}
                for r in self.log._all("select * from plans where gone is null and (? is null or work=?) order by next, id", work, work)]

    def view(self):
        """For the app."""
        return [{"id": p["id"], "work": p["work"], "who": p["who"], "text": p["text"][:600], "says": when.say(p["rule"]), "next": p["next"], "by": p["by"], "check": self.about(p["test"]), "trouble": p["trouble"]} for p in self.rows()]

    @staticmethod
    def about(test):
        return "" if not test else f"Only when {test['url']} doesn't work" if test["kind"] == "site" else f"Only when {test['path']} is older than {test['hours']} hours"

    # ---- setting them
    def add(self, by, work, who, text, rule, test=None):
        log, text = self.log, hide(str(text).strip())
        if not 1 <= len(text) <= 4000:
            raise CallError("say in up to 4000 characters what it should do")
        try:
            rule, test = when.valid(rule), checks.valid({"hours": 24, **test} if test.get("kind") == "file" else test) if test else None
        except ValueError as e:
            raise CallError(str(e))
        if rule["every"] == "minutes" and not test:
            raise CallError("without a check, once a day is the most often, because each call uses up the AI's allowance. Choose a day and a time, or add a check")
        with log.lock:
            w = log.works.get(work)
            if w["hidden"] or who not in w["members"] or NEW in who:
                raise CallError("that AI has no chat in this project")
            if by == who:
                raise CallError("you can't ring yourself. Choose another AI of the project")
            if len(self.rows(w["id"])) >= MOST:
                raise CallError(f"there are already {MOST} planned calls in this project. Take one off first")
            now = log.now()
            first = now if rule["every"] == "minutes" else when.following(rule, now)
            if not first:
                raise CallError("that time is already over")
            cur = log.db.execute("insert into plans (work, who, text, rule, test, by, next, created) values (?,?,?,?,?,?,?,?)",
                                 (w["id"], who, text, json.dumps(rule), json.dumps(test) if test else None, by, first, now))
        self.say(f"planned call {cur.lastrowid} set by {by}: {when.say(rule)}")
        return cur.lastrowid

    def drop(self, plan):
        with self.log.lock:
            if not any(p["id"] == int(plan) for p in self.rows()):
                raise CallError("there is no such planned call")
            self.log.db.execute("update plans set gone=? where id=?", (self.log.now(), int(plan)))

    def owner(self, action, b):
        if action == "plan_add":
            return {"id": self.add(OWNER, int(b["id"]), str(b["who"]), b["text"], b["rule"], b.get("check"))}
        if action == "plan_drop":
            self.drop(b["id"])
            return {"ok": True}
        raise CallError("unknown request")

    def asked(self, agent, text):
        """Muse sets them for the owner, in one line."""
        parts, log = [x.strip() for x in str(text).split("|")], self.log
        mine = [w for w in log.works.all() if not w["hidden"] and agent in w["members"]]
        plans = [p for w in mine for p in self.rows(w["id"])]
        if parts == ["list"]:
            return "\n".join(f"{p['id']}: {when.say(p['rule'])}, {log.name(p['who'])} in {log.works.get(p['work'])['name']}: {p['text'][:200]}{'. ' + self.about(p['test']) if p['test'] else ''}" for p in plans) or "Nothing is planned in your projects."
        gone = re.fullmatch(r"remove (\d+)", parts[0], re.I)
        if gone and len(parts) == 1:
            if int(gone[1]) not in [p["id"] for p in plans]:
                raise CallError("there is no such planned call in your projects")
            self.drop(gone[1])
            return "It is taken off."
        if len(parts) not in (3, 4):
            raise CallError(HOW)
        app, _, name = parts[1].partition(" in ")
        found = [(w, m) for w in mine for m in w["members"] if app_of(m) == app.strip().lower() and m != agent and NEW not in m and (not name or w["name"].lower() == name.strip().lower())]
        if len(found) != 1:
            raise CallError(f"say which AI and which project, for example: claude in {mine[0]['name'] if mine else '<project>'}. Your projects: {', '.join(w['name'] for w in mine) or 'none'}")
        try:
            rule = when.understand(parts[0], log.now())
        except ValueError as e:
            raise CallError(f"{e}\n{HOW}")
        test = None
        if len(parts) == 4:
            site, file = re.fullmatch(r"site (\S+)", parts[3], re.I), re.fullmatch(r"file (.+?) (\d+)", parts[3], re.I)
            test = {"kind": "site", "url": site[1]} if site else {"kind": "file", "path": file[1], "hours": int(file[2])} if file else None
            if not test:
                raise CallError(HOW)
            if file and log.places and not log.places.ok(test["path"], made=False):  # an AI may only look where the owner's AIs work
                raise CallError("that file is in no folder of your projects, so only the owner can plan a check of it")
        (w, who), = found
        n = self.add(agent, w["id"], who, parts[2], rule, test)
        return f"Planned as number {n}: {when.say(rule)}, {log.name(who)} in {w['name']}. The owner sees it in the app and can take it off there."

    # ---- doing them
    def waits(self, p, w):
        """It is time, but the owner stopped this for now. Then it runs once when that is over."""
        log = self.log
        return log.paused() or app_of(p["who"]) in w["off"] or bool(log.stops and log.stops.view(w["id"]))

    def step(self):
        for p in self.rows():
            try:
                self.turn(p)
            except Exception as e:  # one that can't be rung holds up no other, and is not lost
                self.say(f"planned call {p['id']}: {type(e).__name__}: {e}; again in ten minutes")
                self.log.db.execute("update plans set next=?, gone=null where id=?", (self.log.now() + LATE, p["id"]))

    def turn(self, p):
        log = self.log
        with log.lock:
            now, w = log.now(), log.works.get(p["work"])
            if w["hidden"] or p["who"] not in w["members"]:
                log.db.execute("update plans set gone=? where id=?", (now, p["id"]))
                self.say(f"planned call {p['id']} ended: its project or chat is gone")
                return
            if p["next"] > now or p["id"] in self.looking or self.waits(p, w):
                return
            after = when.following(p["rule"], now)
            log.db.execute("update plans set next=?, gone=? where id=?", (after or p["next"], None if after else now, p["id"]))
            if p["call"] and log.get(p["call"])["state"] in ("ringing", "answered", "waiting_for_owner"):
                self.say(f"planned call {p['id']} left out: the last one is still open")
                return
            if not p["test"]:
                self.ring(p, now)
                return
            self.looking.add(p["id"])
        self.start(lambda p=p: self.check(p))  # a slow website holds up nothing else

    start = staticmethod(lambda work: threading.Thread(target=work, daemon=True).start())

    def check(self, p):
        try:
            found = self.look(p["test"])
            if found is None:  # this PC has no internet, so nobody knows
                return
            with self.log.lock:
                now = self.log._all("select gone, trouble from plans where id=?", p["id"])[0]
                if found and not p["trouble"] and (not now["gone"] or p["rule"]["every"] == "once"):  # once for each time it breaks
                    self.ring(p, self.log.now(), found)
                self.log.db.execute("update plans set trouble=?, looked=? where id=?", (found or None, self.log.now(), p["id"]))
        except Exception as e:
            self.say(f"planned call {p['id']}: the check failed: {type(e).__name__}: {e}")
        finally:
            self.looking.discard(p["id"])

    def ring(self, p, now, found=""):
        log, late = self.log, now - p["next"] > LATE and not p["test"]
        why = f"The switchboard checked by itself and found: {found}. You are not rung about it again until it was well in between." if found else \
            f"This call was planned: {when.say(p['rule'])}." + (f" It was due on {time.strftime('%d %B at %H:%M', time.localtime(p['next']))}, but the PC was off or the work was stopped, so it comes now, once." if late else "")
        c = log.ring(p["by"], p["who"], f"{p['text']}\n\n({why})", work=p["work"])
        log.db.execute("update plans set call=? where id=?", (c["id"], p["id"]))
        self.say(f"planned call {p['id']}: call {c['id']}")
