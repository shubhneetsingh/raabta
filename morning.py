"""The morning summary: what was finished since yesterday evening, for each project. Counted from the calls and the changed files. No AI."""
import time

from today import finished, start

EVENING, EARLY, ALERT, NOON = 20, 5, 8, 12  # hours: from when it counts, when it can be seen, when the phone says so, when it is over
KEEP = 60  # seconds: the app asks far more often than anything changes here


class Morning:
    def __init__(self, log):
        self.log, self.kept = log, (0, None)

    def today(self):
        return time.strftime("%Y-%m-%d", time.localtime(self.log.now()))

    def seen(self):
        self.log.db.execute("insert or replace into settings values ('morning_seen', ?)", (self.today(),))
        self.kept = (0, None)

    def view(self):
        """None when there is nothing to say, or it is not morning, or the owner has seen it."""
        log, now = self.log, self.log.now()
        if not EARLY <= time.localtime(now).tm_hour < NOON or log._all("select 1 from settings where name='morning_seen' and value=?", self.today()):
            return None
        if not 0 <= now - self.kept[0] < KEEP:
            self.kept = (now, self.count(now))
        return self.kept[1]

    def count(self, now):
        log = self.log
        since = start(now, 1) + EVENING * 3600
        rows = {k: {"key": k, "done": sum(not i["bad"] for i in g), "bad": sum(i["bad"] for i in g), "files": 0} for k, g in finished(log, since, now).items()}
        if getattr(log, "changes", None):
            here = {w["id"] for w in log.works.all() if not w["hidden"]}
            for work, n in log.changes.count(since, now).items():
                if n and work in here:
                    rows.setdefault(f"w{work}", {"key": f"w{work}", "done": 0, "bad": 0, "files": 0})["files"] = n
        planned = sum(p["next"] < start(now, -1) and not p["check"] for p in log.plans.view()) if getattr(log, "plans", None) else 0
        return {"since": since, "rows": sorted(rows.values(), key=lambda r: -(r["done"] + r["bad"])), "planned": planned} if rows else None

    def due(self):
        return [(f"morning {self.today()}", "Your morning summary is ready")] if time.localtime(self.log.now()).tm_hour >= ALERT and self.view() else []
