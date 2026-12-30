"""Tells the owner when two AIs ring each other unusually often. Nothing is stopped: the owner decides. No AI."""
from collections import Counter, defaultdict

from core import OWNER, CallError

MANY, HOUR = 15, 3600  # calls between the same two in one hour. The busiest hour of a project until 30 December 2026 had 8 in all
SHOWN, FINE = 6 * 3600, 12 * 3600  # how long the warning stays without an answer; how long "It's fine" holds


class Chatter:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say = log, say
        with log.lock:
            log.db.execute("create table if not exists chatter (id integer primary key, a text, b text, work int, n int, at real, ok real)")

    def step(self):
        log = self.log
        with log.lock:
            now, pairs = log.now(), defaultdict(list)
            for c in log._all("select * from calls where created>? and kind='call' and sender<>? and receiver<>?", now - HOUR, OWNER, OWNER):
                pairs[tuple(sorted((c["sender"], c["receiver"])))].append(c)
            for (a, b), calls in pairs.items():
                if len(calls) < MANY:
                    continue
                last = log._all("select * from chatter where a=? and b=? order by id desc limit 1", a, b)
                if last and (last[0]["ok"] or 0) > now - FINE:
                    continue
                if last and not last[0]["ok"] and last[0]["at"] > now - SHOWN:
                    log.db.execute("update chatter set n=max(n,?) where id=?", (len(calls), last[0]["id"]))
                    continue
                works = log.works.all() if log.works else []
                work = Counter(log.works.of(c, works) for c in calls).most_common(1)[0][0] if works else None
                log.db.execute("insert into chatter (a, b, work, n, at) values (?,?,?,?,?)", (a, b, work, len(calls), now))
                self.say(f"{log.name(a)} and {log.name(b)} rang each other {len(calls)} times in an hour")

    def open(self):
        return self.log._all("select * from chatter where ok is null and at>? order by id", self.log.now() - SHOWN)

    def view(self):
        return [{k: r[k] for k in ("id", "a", "b", "work", "n")} for r in self.open()]

    def due(self):
        return [(f"chatter {r['id']}", "Two of your AIs ring each other unusually often") for r in self.open()]

    def owner(self, action, b):
        log = self.log
        with log.lock:
            row = next((r for r in self.open() if r["id"] == int(b["id"])), None)
            if not row:
                raise CallError("this warning is over")
            if action == "chatter_stop":
                if not row["work"]:
                    raise CallError("these two are in no project together")
                log.stops.press(row["work"])
            log.db.execute("update chatter set ok=? where id=?", (log.now(), row["id"]))
        return {"ok": True}
