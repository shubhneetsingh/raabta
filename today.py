"""What was finished on one day, sorted by project, for the app's Today page. Only reads the calls that are there. No AI."""
import re
import time

from core import OWNER

SHORT, NEWS, TEXT = 40, 120, 240  # letters: less is only "ok"; an answer to a result must say more than "thanks"; how much is shown
NOTHING = ("answered in the chat", "cancelled by the owner", "picked up")


def start(now, back):
    y, m, d = time.localtime(now)[:3]
    return time.mktime((y, m, d - back, 0, 0, 0, 0, 0, -1))  # the owner's own midnight, also when the clocks change


def brief(text):
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= TEXT:
        return text
    cut = text[:TEXT]
    end = max(cut.rfind(x) for x in (". ", "! ", "? "))
    return cut[:end + 1] if end > TEXT // 3 else cut.rsplit(" ", 1)[0] + " ..."


def key(c, places, work=None):
    """The page in the app where this call is: a project with a task list, a project, or the talk between these chats."""
    if c["kind"] != "task" and any(k == f"w{work}" for k, _, _ in places):
        return f"w{work}"
    places = [p for p in places if p[2]]  # only a project with a task list is still found by who talks
    members = {n for n in (c["sender"], c["receiver"]) if n != OWNER}
    fits = [k for k, m, board in places if members <= m and board == (c["kind"] == "task")] or [k for k, m, _ in places if members <= m]
    return fits[0] if fits else "o" + "+".join(sorted(members))


def finished(log, since, until):
    """What was finished in that time, for each page of the app, newest first."""
    places = [(f"w{w['id']}", set(w["members"]), False) for w in (log.works.view() if log.works else [])] + \
             [(f"b{p['id']}", set(p["members"]), True) for p in log.board.view(100)]
    groups, works = {}, log.works.all() if log.works else []
    for c in log._all("select * from calls where finished>=? and finished<? and state in ('done','failed','missed') and receiver<>? order by finished desc, id desc", since, until, OWNER):
        text = (c["result"] or "").strip()
        if text in NOTHING or text.startswith("given to ") or ":new-" in c["receiver"]:
            continue
        bad = c["state"] != "done"
        if not bad and len(text) < (NEWS if c["kind"] == "callback" else SHORT):
            continue
        g = groups.setdefault(key(c, places, log.works.of(c, works) if log.works else None), [])
        g.append({"id": c["id"], "who": c["receiver"], "at": c["finished"], "text": brief(log.show.files(c)[1]["result"] if log.show and text else text) or "No answer", "bad": bad,
                  **({"files": [{k: f[k] for k in ("key", "name", "kind")} for f in log.show.files(c)[0] if f["where"] == "result"][:6]} if log.show else {})})
    return groups


def day(log, back=0):
    back = max(0, min(6, int(back)))
    now = log.now()
    since, until = start(now, back), start(now, back - 1)
    return {"back": back, "from": since, "groups": [{"key": k, "count": sum(not i["bad"] for i in g), "items": g[:12]} for k, g in finished(log, since, until).items()]}
