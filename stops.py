"""The owner's Stop button. The AIs that are at work hear it at once, also in the middle of a call, and everything else in the project
waits. Nothing is thrown away: their open calls are put back in line and ring again when the owner presses Continue. No AI."""
import json
import re
import time

from core import OWNER, CallError, app_of, phone_command

ALL = 0  # the switch "Pause everything" stops all projects
LATE = 600  # seconds after which the owner hears that an AI has not confirmed yet
GIVE_UP = 3600
FRESH = 6 * 3600  # so long after Continue a call still says that the owner pressed it
GO = re.compile(r"\b(?:continue|resume|go on|carry on|chalu|shuru|jaari|jari)\b", re.I)
NOT = re.compile(r"\b(?:don.?t|do not|not|never|mat|nahi|until|when|after|before)\b", re.I)
STOPPED, GOES_ON, OFF, ON = "The owner pressed Stop", "The owner pressed Continue", "The owner switched you off", "The owner switched you on again"  # how these messages begin; the app shows them as one word


class Stops:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say = log, say
        log.db.execute("create table if not exists stops (id integer primary key, work integer, at real, lifted real)")
        if not any(r["name"] == "who" for r in log.db.execute("pragma table_info(stops)")):
            log.db.execute("alter table stops add column who text")  # one AI that was switched off for the project; empty is everybody
        if not any(r["name"] == "went_on" for r in log.db.execute("pragma table_info(stops)")):
            log.db.execute("alter table stops add column went_on integer")  # 1: the owner pressed Continue. A stop also ends when its project is removed
            log.db.execute("update stops set went_on=1 where lifted is not null and (work=0 or work in (select id from works where hidden is null or hidden=0))")
        for r in log._all("select s.id, s.who, w.members from stops s join works w on w.id=s.work where s.lifted is null and s.who is not null"):  # until 0.5 an app's name was enough
            found = [m for m in json.loads(r["members"]) if app_of(m) == r["who"]]
            if found:
                log.db.execute("update stops set who=? where id=?", (found[0], r["id"]))
        log.db.execute("create table if not exists stop_calls (call integer primary key, stop integer)")
        log.db.execute("create table if not exists set_aside (call integer primary key, stop_call integer)")  # work that was begun and rings again

    # ---- reading
    def active(self):
        return {r["work"]: r for r in self.log._all("select * from stops where lifted is null and who is null")}

    def singles(self):
        """The AIs that are switched off, each for one project."""
        return self.log._all("select * from stops where lifted is null and who is not null")

    def find(self, work, who=None):
        return next((r for r in self.singles() if (r["work"], r["who"]) == (work, who)), None) if who else self.active().get(work)

    def row(self, call):
        """The stop that holds this call back, or None."""
        on, off = self.active(), self.singles()
        if not on and not off or call["kind"] == "stop":
            return None
        row = on.get(ALL)
        if not row and off:
            row = next((r for r in off if r["who"] == call["receiver"] and self.about_this(call, self.log.works.get(r["work"]))), None)
        if not row:
            row = on.get(self.log.works.of(call)) or next((on[w["id"]] for w in self.log.works.all() if w["id"] in on and ":" in call["receiver"] and call["receiver"] in w["members"]), None)
        new = call["sender"] == OWNER and call["kind"] != "task" and row and call["created"] > row["at"]  # what the owner writes after it still arrives
        return None if new else row

    def went_on(self, call):
        """The chat, and the operator that passes the call on, may only have heard of the Stop. This says that it is over, and only if the owner ended it."""
        if call["kind"] == "stop" or self.held(call) or str(call["message"]).startswith((GOES_ON, ON)):
            return ""
        for r in self.log._all("select * from stops where went_on=1 and lifted>? order by lifted desc", self.log.now() - FRESH):
            w = self.log.works.get(r["work"]) if r["work"] else None
            if (not r["who"] or r["who"] in (call["receiver"], app_of(call["receiver"]))) and self.about_this(call, w):
                name, off, on = w["name"] if w else "everything", *(time.strftime("%H:%M", time.localtime(t)) for t in (r["at"], r["lifted"]))
                return (f"The owner switched {self.log.works.label(w, r['who'])} off for {name} at {off} and on again at {on}, so this call may go on." if r["who"] else
                        f"The owner pressed Stop for {name} at {off} and Continue at {on}, so this call may go on.")
        return ""

    def held(self, call):
        return bool(self.row(call))

    def told(self, row):
        return self.log._all("select c.* from stop_calls s join calls c on c.id=s.call where s.stop=? order by c.id", row["id"])

    def view(self, work=ALL, who=None):
        """For the app: since when, and who has not confirmed yet."""
        row = self.find(work, who)
        if not row:
            return None
        calls = self.told(row)
        return {"at": row["at"], "waits": [c["receiver"] for c in calls if c["state"] in ("ringing", "answered")],
                "failed": [c["receiver"] for c in calls if c["state"] in ("failed", "missed")], "told": [c["receiver"] for c in calls if c["state"] == "done"]}

    # ---- the owner's two buttons
    def press(self, work=ALL, who=None):
        """who: only this AI, because the owner switched it off for the project."""
        log = self.log
        with log.lock:
            if self.find(work, who):
                return self.view(work, who)
            w = log.works.get(work) if work else None
            log.db.execute("insert into stops (work, at, who) values (?,?,?)", (work, log.now(), who))
            row = self.find(work, who)
            open_ = [c for c in log._all("select * from calls where state='answered' and receiver<>? and kind<>'stop'", OWNER) if self.about_this(c, w) and who in (None, c["receiver"])]
            chats = {m for x in ([w] if w else [x for x in log.works.all() if not x["hidden"]]) for m in x["members"]} | {c["receiver"] for c in open_}
            busy = [m for m in sorted(chats) if ":new-" not in m and who in (None, m) and (  # one that does nothing now is not woken only to stop
                any(c["receiver"] == m and not log.stopped(c) for c in open_) or ":" in m and log.asked and log.asked.at_work(m))]
            for m in busy:
                name = f"the project {w['name']}" if w else "everything"
                c = log.ring(OWNER, m, kind="stop", work=work or None, also=[x for x in busy if x != m], message=(
                    f"{OFF if who else STOPPED} for {name}. Stop now, before you do anything else.\n"
                    "- Programs you started for it that are still running: stop them safely, and let a file that is being saved finish. Leave programs you did not start alone.\n"
                    "- Delete nothing and undo nothing.\n- Start nothing new and ring nobody.\n- Note where you are, so that you can carry on later."))
                log.db.execute("insert into stop_calls values (?,?)", (c["id"], row["id"]))
            log.db.execute("update calls set tries=0, next_try=0 where state='ringing' and kind<>'stop' and tries>0 and id in (%s)" %
                           ",".join(str(c["id"]) for c in log._all("select * from calls where state='ringing' and tries>0") if self.held(c)))
            if who:  # the others don't wait for it: they get their calls back and go on
                for c in log._all("select * from calls where kind='call' and sender<>? and state in ('ringing','answered')", OWNER):
                    if c["receiver"] == who and self.about_this(c, w):
                        log.finish(c["id"], "done", f"The owner has switched {log.works.label(w, who)} off for {w['name']}, so it did not do this. Do its part yourself if it is needed, or leave it and say so in your result.")
            told = self.view(work, who)
            self.say(f"{f'{who} switched off' if who else 'stop pressed'} for {w['name'] if w else 'everything'}: {len(told['waits'])} at work")
            return told

    def about_this(self, call, w):
        return not w or self.log.works.of(call) == w["id"] or ":" in call["receiver"] and call["receiver"] in w["members"]

    def lift(self, work=ALL, who=None, button=True):
        """button: the owner wants the work to go on. Not when the project is only removed."""
        log = self.log
        with log.lock:
            row = self.find(work, who)
            if not row:
                return
            log.db.execute("update stops set lifted=?, went_on=? where id=?", (log.now(), int(button), row["id"]))
            name = log.works.get(work)["name"] if work else "everything"
            for c in self.told(row):
                kept = log._all("select a.call from set_aside a join calls c on c.id=a.call where a.stop_call=? and c.state='ringing'", c["id"])
                if c["state"] in ("ringing", "answered"):
                    log._set(c["id"], state="failed", result="picked up", finished=log.now())  # nothing to show
                if not button or c["state"] == "ringing" and not c["tries"] or c["state"] == "missed" or kept or not who and any(r["who"] == c["receiver"] and work in (ALL, r["work"]) for r in self.singles()):
                    continue  # it never heard of it, or its own calls ring again and say so
                log.ring(OWNER, c["receiver"], work=work or None, message=f"{ON if who else GOES_ON} for {name}. Carry on where you left off."
                         + (f" When you stopped, you said: {str(c['result'])[:1500]}" if c["state"] == "done" else "") + "\nIf nothing is left to do, just finish this call.")
            self.say(f"{f'{who} switched on' if who else 'continue pressed' if button else 'stop ended'} for {name}")

    def typed(self, work, text):
        """The owner writes only "continue" in a stopped project: that is the button."""
        if work and int(work) in self.active() and len(text.split()) <= 6 and GO.search(text) and not NOT.search(text):
            self.lift(int(work))
            return True
        return False

    # ---- how a stop reaches an AI
    def next(self, agent):
        """The stop to deliver now. It goes before everything else, also to a chat that is working."""
        log, now = self.log, self.log.now()
        for c in log._all("select * from calls where (receiver=? or receiver like ?) and kind='stop' and state='ringing' order by id", agent, agent + ":%"):
            if c["next_try"] > now:
                continue
            if c["tries"] >= log.limits["tries"]:
                log.finish(c["id"], "missed", f"{log.name(c['receiver'])} did not answer")
                continue
            log._set(c["id"], tries=c["tries"] + 1, next_try=now + log.limits["answer_seconds"])
            return {**log.get(c["id"]), "about": ""}
        return None

    def tell(self, call, phone):
        """An AI that can't be rung while it works, such as Muse, hears it when it checks in or finishes a call."""
        log = self.log
        with log.lock:
            for c in log._all("select * from calls where receiver=? and kind='stop' and state='ringing'", call["receiver"]):
                log.answer(c["id"])
                log._set(c["id"], heard=log.now())
                self.say(f"call {c['id']}: {log.name(c['receiver'])} heard the stop when it checked in")
                return f"\n\n{c['message']}\nThen finish with what is done and what is left: " + (f"{phone} hang_up {c['code']} \"<result>\"" if phone else f"hang_up with code {c['code']}")
            if self.held({**call, "sender": "", "created": 0}):
                return "\n\nThe owner has stopped this work. Start nothing new and ring nobody until you are rung again."
        return ""

    def waits(self, call):
        """What an AI reads when it rings somebody in a stopped project."""
        row = self.row(call)
        if row and row["who"]:
            return f"The owner has switched {self.log.works.label(self.log.works.get(row['work']), row['who'])} off for this project, so call {call['id']} waits until they switch it on. Do not wait for it."
        return f"The owner has stopped this work, so call {call['id']} waits until they press Continue. Start nothing new, and do not wait for it." if self.held(call) else ""

    # ---- afterwards
    def ended(self, c, state):
        """The AI confirmed. The calls it was busy with go back in line."""
        if state == "done":
            for x in self.log._all("select * from calls where receiver=? and state='answered' and kind<>'stop'", c["receiver"]):
                if self.held({**x, "created": 0}):
                    self.put_back(x, c["id"])

    def put_back(self, call, stop_call=None):
        """Work that was begun and rings again later. The chat then hears that it is not new."""
        self.log.db.execute("insert or replace into set_aside values (?,?)", (call["id"], stop_call))
        self.log._set(call["id"], state="ringing", tries=0, next_try=0, answered=None, heard=None, note=None)

    def about(self, call):
        rows = self.log._all("select c.result from set_aside a left join calls c on c.id=a.stop_call where a.call=?", call["id"])
        if not rows:
            return ""
        said = rows[0]["result"]
        return ("You had this call before" + (" when the owner pressed Stop. They want you to carry on now." if said else ", but could not finish it.")
                + (f" When you stopped, you said: {said[:1500]}" if said else "") + "\nLook at how things are now, carry on from there, and do not do finished work again.")

    def step(self):
        """Once a second: an AI that ended its turn after hearing it has stopped, also if it did not say so."""
        log = self.log
        for c in log._all("select c.* from calls c join stop_calls s on s.call=c.id where c.state='answered'"):
            if log.stopped(c):
                log.finish(c["id"], "done", "It has stopped.")
            elif log.awake(c["answered"]) > GIVE_UP:
                log.finish(c["id"], "failed", f"{log.name(c['receiver'])} did not say that it stopped")
        for r in self.singles():  # taken out of the project for good: over as soon as it has stopped
            if r["who"] not in log.works.get(r["work"])["members"] and not self.view(r["work"], r["who"])["waits"]:
                self.lift(r["work"], r["who"], button=False)

    def due(self):
        """For the phone alerts: all have stopped, so the PC can be closed; or one has not."""
        out = []
        for row in [*self.active().values(), *self.singles()]:
            calls = self.told(row)
            for c in calls:
                if c["state"] in ("ringing", "answered") and self.log.awake(row["at"]) > LATE or c["state"] in ("failed", "missed"):
                    out.append((f"stop {row['id']} {c['receiver']}", f"{self.log.nickname(c['receiver'])} has not confirmed that it stopped"))
            if calls and all(c["state"] == "done" for c in calls):
                out.append((f"stopped {row['id']}", "Your AIs have stopped" if len(calls) > 1 else f"{self.log.nickname(calls[0]['receiver'])} has stopped"))
        return out
