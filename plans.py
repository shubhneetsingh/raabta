"""Calls at a set time: RAABTA rings an AI of a project by itself, for example every day at nine. The owner sets them in the app, or asks Muse to.
With a check, such as "is this website up", RAABTA looks for itself and rings the AI only when something is wrong.
A regular look at a project rings only when something happened in it since the last one. No AI."""
import json
import re
import threading
import time

import checks
import when
from core import OWNER, QUIET, CallError, app_of
from hide import hide

MOST = 10  # for each project
LATE = 600  # seconds: later than this, the PC was off or everything was paused, and the AI is told so
NEW = ":new-"
HOW = ('Write it like this: "every day 9:00 | claude in <project> | what it should do". To ring it only when something is wrong, add a check at the end: '
       '"every 30 minutes | claude in <project> | find out why and repair it | site https://example.com" or "every day 9:00 | ... | ... | file C:/backup.zip 24", which means changed in the last 24 hours. '
       'For a regular look at the project that is left out when nothing happened in it: "every 4 hours | claude in <project> | see how it goes, and say what the owner has to know | changes". '
       'Also possible: "list", and "remove 3".')


class Plans:
    def __init__(self, log, say=lambda text: None, look=checks.look):
        self.log, self.say, self.look, self.looking = log, say, look, set()
        with log.lock:
            log.db.execute("""create table if not exists plans (id integer primary key, work int, who text, text text, rule text, test text, by text,
                next real, call int, trouble text, looked real, created real, gone real)""")
            if "settled" not in {r["name"] for r in log.db.execute("pragma table_info(plans)")}:
                log.db.execute("alter table plans add column settled real")  # what the AI of a regular look changed itself is no news for the next one

    def rows(self, work=None):
        return [{**r, "rule": json.loads(r["rule"]), "test": json.loads(r["test"]) if r["test"] else None}
                for r in self.log._all("select * from plans where gone is null and (? is null or work=?) order by next, id", work, work)]

    def view(self):
        """For the app."""
        return [{"id": p["id"], "work": p["work"], "who": p["who"], "text": p["text"][:600], "says": when.say(p["rule"]), "next": p["next"], "by": p["by"], "check": self.about(p["test"]), "trouble": p["trouble"]} for p in self.rows()]

    @staticmethod
    def about(test):
        return "" if not test else "Only when something changed" if test["kind"] == "news" else f"Only when {test['url']} doesn't work" if test["kind"] == "site" else f"Only when {test['path']} is older than {test['hours']} hours"

    # ---- setting them
    def add(self, by, work, who, text, rule, test=None):
        log, text = self.log, hide(str(text).strip())
        if not 1 <= len(text) <= 4000:
            raise CallError("say in up to 4000 characters what it should do")
        try:
            rule, test = when.valid(rule), {"kind": "news"} if test and test.get("kind") == "news" else checks.valid({"hours": 24, **test} if test.get("kind") == "file" else test) if test else None
        except ValueError as e:
            raise CallError(str(e))
        if rule["every"] == "minutes" and not test:
            raise CallError("without a check, once a day is the most often, because each call uses up the AI's allowance. Choose a day and a time, or add a check")
        news = bool(test) and test["kind"] == "news"
        if news and rule["every"] == "minutes" and rule["n"] < 60:
            raise CallError("once an hour is the most often for a look at the project")
        with log.lock:
            w = log.works.get(work)
            if w["hidden"] or who not in w["members"] or NEW in who:
                raise CallError("that AI has no chat in this project")
            if by == who:
                raise CallError("you can't ring yourself. Choose another AI of the project")
            if len(self.rows(w["id"])) >= MOST:
                raise CallError(f"there are already {MOST} planned calls in this project. Take one off first")
            now = log.now()
            first = now if rule["every"] == "minutes" and not news else when.following(rule, now)
            if not first:
                raise CallError("that time is already over")
            cur = log.db.execute("insert into plans (work, who, text, rule, test, by, next, created, looked) values (?,?,?,?,?,?,?,?,?)",
                                 (w["id"], who, text, json.dumps(rule), json.dumps(test) if test else None, by, first, now, now if news else None))
        if news and log.changes:
            self.start(lambda: log.changes.step(only=w["id"]))  # so that the first look has something to compare with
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
        found = [(w, m) for w in mine for m in w["members"] if app.strip().lower() in (app_of(m), m.lower()) and m != agent and NEW not in m and (not name or w["name"].lower() == name.strip().lower())]
        if len(found) > 1 and len({w["id"] for w, m in found}) == 1:
            w = found[0][0]
            raise CallError(f"{app.strip().capitalize()} has {len(found)} chats in {w['name']}. Write the one you mean by its address: " + "; ".join(f"{m} in {w['name']} = {log.name(m)}" for _, m in found))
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
            test = {"kind": "news"} if parts[3].lower() == "changes" else test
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
        return log.paused() or p["who"] in w["off"] or bool(log.stops and log.stops.view(w["id"]))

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
            if p["id"] in self.looking:
                return
            if p["call"] and p["test"] and p["test"]["kind"] == "news" and (log.get(p["call"])["finished"] or 0) > (p["settled"] or 0):
                self.looking.add(p["id"])
                self.start(lambda: self.settle(p))
                return
            if p["next"] > now or self.waits(p, w):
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
            if p["test"]["kind"] == "news":
                return self.news(p)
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

    def settle(self, p):
        """The AI of a regular look has finished: what is in the folder now is known."""
        try:
            now = self.log.now()
            if self.log.changes:
                self.log.changes.step(now, only=p["work"])
            self.log.db.execute("update plans set settled=? where id=?", (now, p["id"]))
        finally:
            self.looking.discard(p["id"])

    def news(self, p):
        """What happened in the project since the last look: calls that ended, and files that changed. Nothing: nobody is rung."""
        log, now = self.log, self.log.now()
        if log.changes:
            log.changes.step(now, only=p["work"])
        with log.lock:
            if not any(x["id"] == p["id"] for x in self.rows()) and p["rule"]["every"] != "once":
                return  # taken off in the meantime
            since, works = p["looked"] or p["created"], log.works.all()
            ended = [c for c in log._all("select * from calls where finished>? and finished<=? and kind in ('call','task') and receiver<>? and coalesce(result,'')<>'cancelled by the owner' "
                                         "and task not in (select task from calls where message like ?) order by finished", since, now, OWNER, f"%{QUIET}%") if log.works.of(c, works) == p["work"]]
            files = log.changes.view(p["work"], max(since, p["settled"] or 0) + .001, now + .001, 8) if log.changes else {"files": [], "more": 0}
            log.db.execute("update plans set looked=? where id=?", (now, p["id"]))
            count = len(files["files"]) + files["more"]
            if not ended and not count:
                self.say(f"planned call {p['id']}: nothing changed, so nobody was rung")
                return
            what = ([f"{len(ended)} call{'s' * (len(ended) != 1)} ended: " + ", ".join(f"{c['id']} ({log.name(c['receiver'])}, {c['state']})" for c in ended[-8:])] if ended else []) + \
                   ([f"{count} file{'s' * (count != 1)} changed: " + ", ".join(f["path"] for f in files["files"]) + (f" and {files['more']} more" if files["more"] else "")] if count else [])
            self.ring(p, now, f"This is a regular look at the project: {when.say(p['rule'])}, and only when something happened in it. Since the last look, {'; '.join(what)}. "
                              f"Look at that, and say only what the owner has to know or decide. If there is nothing, {QUIET}. Then their phone stays silent", True)

    def ring(self, p, now, found="", news=False):
        log, late = self.log, now - p["next"] > LATE and not p["test"]
        why = f"{found}." if news else f"RAABTA checked by itself and found: {found}. You are not rung about it again until it was well in between." if found else \
            f"This call was planned: {when.say(p['rule'])}." + (f" It was due on {time.strftime('%d %B at %H:%M', time.localtime(p['next']))}, but the PC was off or the work was stopped, so it comes now, once." if late else "")
        c = log.ring(p["by"], p["who"], f"{p['text']}\n\n({why})", work=p["work"])
        log.db.execute("update plans set call=? where id=?", (c["id"], p["id"]))
        self.say(f"planned call {p['id']}: call {c['id']}")
