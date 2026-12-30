"""Looks once a day whether a newer version is out. It sends nothing about the owner, downloads nothing and changes nothing. No AI."""
import json
import re
import time
import urllib.request

from core import VERSION

DAY = 86400
PLACE = re.compile(r"[A-Za-z0-9-]{1,39}/(?!\.)[A-Za-z0-9._-]{1,100}")  # owner/name on GitHub


def number(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(text).strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def fetch(place):
    request = urllib.request.Request(f"https://api.github.com/repos/{place}/releases/latest", headers={"Accept": "application/vnd.github+json", "User-Agent": "RAABTA"})
    with urllib.request.urlopen(request, timeout=15) as r:
        return json.loads(r.read(500_000))


class Updates:
    def __init__(self, log, say=lambda text: None, fetch=fetch, now=time.time):
        self.log, self.say, self.fetch, self.now = log, say, fetch, now
        self.place = str(log.cfg.get("updates") or "")
        self.next, self.new = 0, None

    def step(self):
        if not PLACE.fullmatch(self.place) or self.now() < self.next:
            return
        self.next = self.now() + 3600  # no internet right now: again in an hour
        try:
            d = self.fetch(self.place)
        except (OSError, ValueError):
            return
        if not isinstance(d, dict):
            return
        self.next = self.now() + DAY
        there, mine = number(d.get("tag_name")), number(VERSION)
        fresh = bool(there and there > mine and not d.get("draft") and not d.get("prerelease"))
        if fresh and (self.new or {}).get("version") != d["tag_name"].lstrip("v"):
            self.say(f"version {d['tag_name']} is out")
        # the address is put together here, so that a changed answer can't lead the owner somewhere else
        self.new = {"version": ".".join(map(str, there if there[2] else there[:2])), "text": str(d.get("body") or "")[:1500], "link": f"https://github.com/{self.place}/releases/latest"} if fresh else None

    def view(self):
        return {"mine": VERSION, "new": self.new}
