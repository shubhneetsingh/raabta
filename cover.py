"""When a chat goes silent, for example because its usage ran out, the owner can give its work to its partner in the other app.
Everything is kept in the call list, so nothing is lost if the PC or the switchboard restarts. No AI."""
import re
import time

from core import OWNER, CallError, app_of

SILENT = "no answer"


def silent(call):
    return call["state"] == "waiting_for_owner" and str(call["note"] or "").startswith(SILENT)


WHY = re.compile(r"no answer(?: \((\w+)(?: (\d+))?\))?(?:: (.*))?$", re.S)


def why(call):
    """Why a silent call is silent (usage, error, line or nothing known), when it can go on by itself, and the chat's last note."""
    m = WHY.match(str(call["note"] or ""))
    return (m[1] or "", int(m[2] or 0), m[3] or "") if m else ("", 0, "")


def clock(t):
    return time.strftime("%H:%M on %d %B", time.localtime(t))


class Cover:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say, self.started = log, say, log.now()
        self.at = {}  # when each call was found silent
        self.unplugged = lambda agent: False  # the switchboard says whether nobody has listened for an app for a while
        log.db.execute("create table if not exists covers (call integer primary key, away text, by text, since real, back real)")

    # ---- noticing
    def helper(self, call):
        """The partner that can do this call's work: a chat in another app that works with the silent one."""
        who, log = call["receiver"], self.log
        if call["kind"] in ("task", "stop") or who == OWNER or not log.partners or log.cfg["agents"].get(app_of(who), {}).get("connector") not in ("chat", "sidecar"):
            return None
        rows = log._all("select a, b from partners where a=? or b=? order by at desc", who, who)
        for other in [r["b"] if r["a"] == who else r["a"] for r in rows] + [call["sender"]]:
            if ":" in other and app_of(other) != app_of(who) and log.partners.chat(other) and not self.away(other) and not (log.works and log.works.off_between(who, other)):
                return other
        return None

    def minutes(self, call, usual):
        """A Claude chat says when it starts, so if it has not, its silence shows sooner."""
        starts = self.log.cfg["agents"].get(app_of(call["receiver"]), {}).get("connector") == "chat"
        if call["kind"] == "task" or call["heard"] or not starts or call["answered"] < self.started or not self.helper(call):
            return usual
        return self.log.limits.get("late_minutes", 15)

    def hold(self, call, reason="", until=0):
        """Instead of giving up on a silent call, keep it for the owner to decide. False if nobody could take over."""
        if not self.helper(call):
            return False
        self.log._set(call["id"], state="waiting_for_owner", note=SILENT + (f" ({reason}{f' {int(until)}' if until else ''})" if reason else "") + (f": {call['note']}" if call["note"] and call["heard"] else ""))
        self.at[call["id"]] = self.log.now()
        self.say(f"call {call['id']}: {self.log.name(call['receiver'])} is silent{f' ({reason})' if reason else ''}, waiting for you")
        return True

    def sweep(self):
        """Calls that could not even be passed on, because nobody listens for that app."""
        late = self.log.limits.get("late_minutes", 15) * 60
        if self.log.paused() or self.log.just_woke() or self.log.awake(self.started) < late:  # after a restart the apps get time to connect
            return
        for c in self.log._all("select * from calls where state='ringing' and created<?", self.log.now() - late):
            if self.log.awake(c["created"]) >= late and self.unplugged(app_of(c["receiver"])) and not self.quiet(c["receiver"]) and not (self.log.stops and self.log.stops.held(c)):
                self.hold(c, "line")

    def spent(self, call):
        """The chat itself says that its usage ran out during this call. The call goes on when it is back, or the owner gives it to the partner."""
        hit = self.log.asked.spent(call["receiver"]) if self.log.asked else None
        if not hit or hit[0] < max(call["answered"], call["heard"] or 0) - 5:
            return False
        if self.hold(call, "usage", hit[1]):
            return True
        if not hit[1] or not self.log.stops:
            return False
        self.log.stops.put_back(call)  # nobody can take over: it simply rings again at that time
        self.say(f"call {call['id']}: {self.log.name(call['receiver'])} has no usage left, rings again at {clock(hit[1])}")
        return True

    def wake(self):
        """A silent call goes on by itself when what stopped it is over: the usage is back, the app listens again, or the chat works again."""
        log = self.log
        for c in log._all("select * from calls where state='waiting_for_owner' and note like ?", SILENT + "%"):
            reason, until, _ = why(c)
            beat = log.asked.pulse.get(c["receiver"]) if log.asked else None
            works = bool(beat and beat["ok"] > self.at.get(c["id"], self.started) and log.now() - beat["at"] < 900)
            if works and c["answered"]:
                self.alive(c)
            elif works or reason == "line" and not self.unplugged(app_of(c["receiver"])) and not log.just_woke() or \
                    reason == "usage" and (until and until + 60 < log.now() or beat and not log.asked.spent(c["receiver"])):
                if c["answered"] and log.stops:
                    log.stops.put_back(c)
                else:
                    log._set(c["id"], state="ringing", tries=0, next_try=0, note=None, answered=None, heard=None)
            else:
                continue
            self.say(f"call {c['id']}: goes on by itself")

    def alive(self, call):
        """A chat that was thought silent speaks: its call simply goes on."""
        if silent(call):
            self.log._set(call["id"], state="answered", answered=call["answered"] or self.log.now(), heard=self.log.now(), note=None)
            return self.log.get(call["id"])
        return call

    # ---- taking over
    def away(self, address):
        rows = self.log._all("select * from covers where away=? and back is null order by since limit 1", address)
        return rows[0] if rows else None

    def quiet(self, address):
        """True while nothing new should ring there: it is away, or the owner still has to decide about a silent call."""
        return bool(self.away(address) or self.log._all("select 1 from calls where receiver=? and state='waiting_for_owner' and note like ?", address, SILENT + "%"))

    def list(self):
        return self.log._all("select away, by, min(since) since from covers where back is null group by away")

    def take_over(self, call_id):
        log = self.log
        with log.lock:
            c = log.get(call_id)
            by = self.helper(c)
            if not silent(c) or not by:
                raise CallError("this call no longer needs someone else")
            who, giver = log.name(c["receiver"]), c["sender"]
            if giver == by and c["kind"] == "callback":
                ask = f"It was given this, and may not have done anything with it:\n{c['message']}\n\nCarry on with what should happen next, in its place."
            elif giver == by:
                ask = f"You had asked it this:\n{c['message']}\n\nDo it yourself now."
            else:
                ask = f"{'The owner' if giver == OWNER else log.name(giver)} gave it this:\n{c['message']}\n\nDo it now, in its place."
            before = log._all("select * from calls where (receiver=? or sender=?) and sender<>? and receiver<>? and state='done' and id<? order by id desc limit 3",
                              c["receiver"], c["receiver"], by, by, call_id)[::-1]
            seen = "".join(f"\n- {log.name(x['sender'])} to {log.name(x['receiver'])}: {x['message'][:500]}\n  Result: {str(x['result'])[:900]}" for x in before)
            text = (f"{who} is not answering. Its usage has probably run out. The owner wants you to do its part until it is back.\n\n{ask[:7000]}\n\n"
                    + (f"Its last note was: {why(c)[2]}\n" if why(c)[2] else "")
                    + "First look at the files as they are now, because it may have stopped halfway. You may work on its files too. "
                    + "Do not ring it: it is told what you did when it is back." + (f"\n\nWhat it did earlier that you may not know:{seen}" if seen else ""))
            log._set(call_id, state="failed", result=f"given to {log.name(by)} by the owner", finished=log.now())  # if the silent chat turns up, it is told to stop
            n = log.ring(OWNER if giver == by or c["kind"] == "callback" else giver, by, text[:log.limits["message_chars"]])
            log.db.execute("insert into covers values (?,?,?,?,null)", (n["id"], c["receiver"], by, log.now()))
            self.say(f"call {call_id}: given to {log.name(by)} as call {n['id']}")
            return n

    # ---- coming back
    def news(self, address):
        """What was done while a chat was away. After this it counts as back."""
        log = self.log
        with log.lock:
            rows = log._all("select * from covers where away=? and back is null order by call", address)
            if not rows:
                return None
            log.db.execute("update covers set back=? where away=? and back is null", (log.now(), address))
        out = [f"You were away since {clock(rows[0]['since'])}, probably because your usage ran out. Meanwhile {log.name(rows[0]['by'])} did your part."]
        for r in rows:
            c = log.get(r["call"])
            asked = re.split(r"\n\n(?:Do it|Carry on)", c["message"].split("\n\n", 1)[-1])[0].split(":\n", 1)[-1]
            out.append(f"\nCall {c['id']}: {asked[:900]}\n" + (f"Result: {str(c['result'])[:1800]}" if c["state"] == "done" else
                       "It is still working on this, so do not start on it." if c["state"] in ("ringing", "answered") else f"This was not finished ({c['result'] or c['state']})."))
        out.append("\nLook at the files as they are now before you change anything, and do not do finished work again. Then carry on with your own share, if any is left.")
        self.say(f"{log.name(address)} is back")
        return "\n".join(out)

    def back(self, address):
        news = self.news(address)
        if not news:
            raise CallError("that chat is not away")
        return self.log.ring(OWNER, address, news[:self.log.limits["message_chars"]])
