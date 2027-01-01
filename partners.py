"""Which chats belong together: the chat for the same project folder in the other app. If Claude has none, a new one is opened
with Claude's own link; the owner confirms the folder there and presses send. No AI."""
import os
import re
import secrets
import time
from urllib.parse import quote, urlencode

from asked import telling
from core import ADDED, GIVEN, OWNER, CallError, app_of, phone_command, urgent
from mixups import words

AGAIN = 30 * 60  # seconds: how long an open call counts for a second try
ALIKE = .6  # the share of words two calls have in common when one is the other in new words
NEW = ":new-"  # a call for a chat that is still being opened


def open_link(link):
    test = os.environ.get("RAABTA_LINKS")  # tests write links down and open nothing
    if test:
        with open(test, "a", encoding="utf-8") as f:
            f.write(link + "\n")
    else:
        os.startfile(link)


def place(path):
    """A folder in one spelling. A chat in a worktree belongs to the project it was cut from."""
    return re.sub(r"/\.claude/worktrees/.*$", "", path.replace("\\", "/").rstrip("/").lower())


class Partners:
    def __init__(self, log, say=lambda text: None, launch=open_link, now=time.time):
        self.log, self.say, self.launch = log, say, launch
        self.warned = set()  # calls that were nearly made twice, each said once
        self.told = set()  # what a busy chat has already read in full
        log.db.executescript("""create table if not exists partners (a text, b text, at real);
            create table if not exists openings (call integer primary key, app text, folder text, project text);""")

    # ---- finding
    def chat(self, address):
        return next((c for c in self.log.book.chats() if c["address"] == address), None)

    def places(self, address):
        c = self.chat(address)
        return {place(p) for p in c["where"] if p} if c else set()

    def remember(self, a, b):
        with self.log.lock:
            teams = [set(w["members"]) for w in self.log.works.all() if not w["hidden"]] if self.log.works else []
            for x, y in ((a, b), (b, a)):  # one partner in each app, unless the owner put several of its chats in the project
                for r in self.log._all("select a, b from partners where (a=? and b like ?) or (b=? and a like ?)", x, app_of(y) + ":%", x, app_of(y) + ":%"):
                    other = r["b"] if r["a"] == x else r["a"]
                    if other == y or not any({x, y, other} <= t for t in teams):
                        self.log.db.execute("delete from partners where a=? and b=?", (r["a"], r["b"]))
            self.log.db.execute("insert into partners values (?,?,?)", (a, b, self.log.now()))

    def known(self, sender, app):
        for r in self.log._all("select a, b from partners where a=? or b=? order by at desc", sender, sender):
            other = r["b"] if r["a"] == sender else r["a"]
            if app_of(other) == app and self.chat(other):
                return other
        return None

    def target(self, sender, to, call=None):
        """The address for a call. Only an app's name, from a chat that works in a project folder, means its partner there."""
        app, book = str(to).strip().lower(), self.log.book
        how = self.log.cfg["agents"].get(app, {}).get("connector")
        mine = self.places(sender) if ":" in sender else set()
        if how in ("chat", "sidecar") and self.log.works and sender != OWNER:  # several chats of one app in the project, or a place for a new one
            found = self.log.works.empty(sender, app) or self.log.works.fellow(sender, app, call)
            if found:
                return found
        if how in ("chat", "sidecar") and app != app_of(sender):  # what the owner chose counts, whatever folders the chats work in
            found = self.known(sender, app) if ":" in sender else None
            if found:
                return found
        if how not in ("chat", "sidecar") or app == app_of(sender) or not mine:
            found = book.find(to)
            if ":" in found and app_of(found) != app_of(sender) and mine & self.places(found):
                self.remember(sender, found)  # chosen by name once, so it is the partner from now on
            return found
        same = [c for c in book.chats() if c["agent"] == app and mine & {place(p) for p in c["where"] if p}]
        if len(same) == 1:
            self.remember(sender, same[0]["address"])
            return same[0]["address"]
        if same:
            raise CallError(f"{app.capitalize()} has {len(same)} chats for this project. Ring the one that fits by its address, or ask the owner; it is remembered after that: "
                            + "; ".join(f"{c['address']} = {c['title']}" for c in same[:8]))
        if how == "sidecar":
            raise CallError(f"{app.capitalize()} has no chat for this project yet, and only the owner can start one there. Tell the owner: open the project in "
                            f"{app.capitalize()} (folder {sorted(mine)[0]}) and send a first message in a new chat. After that, ring {app} again; the chat is found by itself")
        return app + NEW + secrets.token_hex(4)

    # ---- opening a chat that does not exist yet
    def ring(self, sender, to, text, call=None, sure=False):
        """Rings, also during a call. Returns the new call; for a chat still to be opened it waits for the owner's click. sure: the owner said yes to this very call."""
        log = self.log
        with log.lock:
            receiver = log.works.mate(sender, to, call) if log.works and ":" not in sender else None
            receiver = receiver or self.target(sender, to, call)
            if log.works:
                log.works.may_ring(sender, receiver, call)
            if log.cover and log.cover.away(receiver):
                raise CallError(f"{log.name(receiver)} is away, probably because its usage ran out. Do its part yourself; it is told what you did when it is back")
            self.no_code(text)
            if NEW not in receiver and not sure:
                again = self.again(sender, receiver, text)
                if again:
                    return again
                self.unread(sender, receiver, text)
            if log.works and not sure:
                log.works.check(sender, receiver, text)
            if NEW not in receiver:
                text = self.decided(sender, receiver, text, call)
                if log.works:
                    text = log.works.intro(sender, receiver, text)
                return log.ring_during(call, receiver, text) if call else log.ring(sender, receiver, text)
            app, me, spot = app_of(receiver), self.chat(sender), log.works and log.works.spot(receiver)
            folder = spot["folder"] if spot else re.sub(r"[\\/]\.claude[\\/]worktrees[\\/].*$", "", me["where"][0])
            for r in log._all("select c.id from openings o join calls c on c.id=o.call where c.sender=? and c.state='waiting_for_owner' and o.app=?", sender, app) if not spot else ():
                raise CallError(f"a new {app.capitalize()} chat for this project is already waiting for the owner's click (call {r['id']}). Put everything in that call, or wait")
            if not os.path.isdir(folder):
                raise CallError(f"the project folder {folder} is not on this PC")
            n = log.ring_during(call, receiver, text) if call else log.ring(sender, receiver, text)
            held = n["state"] == "waiting_for_owner"
            project = spot["name"] if spot else me["project"] or os.path.basename(folder)
            log._set(n["id"], state="waiting_for_owner", note=f"new chat for {project}")
            log.db.execute("insert into openings values (?,?,?,?)", (n["id"], app, folder, project))
        self.say(f"call {n['id']}: a new {app} chat is needed for {project}")
        if not held:
            self.open(n["id"])
        return log.get(n["id"])

    def no_code(self, text):
        """The code of a call speaks for the chat that got it. An AI sometimes passes it on, so that the other one can "ring it back"."""
        for code in set(re.findall(r"\b[0-9a-f]{16}\b", str(text))):
            for c in self.log._all("select id from calls where code=?", code):
                raise CallError(f"not sent: your message holds the code of call {c['id']}. It is only for the chat that got that call. Leave out the code and the command around it, and ring again. "
                                "Nobody has to ring you back: you get the result by itself when the other one finishes")

    def again(self, sender, receiver, text):
        """The same call a second time, while the first is still open: on a full PC the caller may not have heard that it went out.
        The same words give back the first call. Nearly the same words are stopped once, in case it is meant as a new call."""
        log, new = self.log, words(text)
        for c in log._all("select * from calls where sender=? and receiver=? and kind='call' and state in ('ringing','answered') and created>? order by id desc", sender, receiver, log.now() - AGAIN):
            old = words(ADDED.split(c["message"])[0])
            if new == old:
                return c
            a, b, key = {w.lower() for w in new}, {w.lower() for w in old}, (sender, receiver, c["id"])
            if len(a) >= 8 and not text.strip().upper().startswith("READY:") and len(a & b) >= ALIKE * len(a | b) and key not in self.warned:
                self.warned.add(key)
                self.say(f"a call from {log.name(sender)} to {log.name(receiver)} was stopped once: nearly the same as call {c['id']}")
                raise CallError(f"not sent: call {c['id']}, which you made {max(1, round((log.now() - c['created']) / 60))} minutes ago, says nearly the same, went out and is still open. "
                                "If you were only trying again, do nothing: you are rung back with the result. If this one is really new, ring again with the same message")
        return None

    def unread(self, sender, receiver, text):
        """An AI with one line often asks again for what has already come back, because it has not looked. It gets that instead, once."""
        log = self.log
        if log.cfg["agents"].get(app_of(sender), {}).get("connector") != "relay" or str(text).strip().upper().startswith("READY:"):
            return
        for c in log._all("select * from calls where sender=? and receiver=? and kind='callback' and reply_to is not null and (state='ringing' or state='answered' and heard is null) order by id desc limit 1", receiver, sender):
            key, asks = (sender, receiver, c["id"]), telling(ADDED.split(str(text))[0])
            both = len(asks & telling(c["message"]))
            if key in self.warned or log.now() - c["created"] < 60 or both < 5 or 2 * both < len(asks):  # a new order about the same thing shares less than half of its words
                return
            self.warned.add(key)
            if c["state"] == "answered":
                log._set(c["id"], heard=log.now())
            self.say(f"a call from {log.name(sender)} to {log.name(receiver)} was stopped once: the answer in call {c['id']} was not read yet")
            raise CallError(f"not sent: {log.name(receiver)} has already answered you, and you have not read it yet. Call {c['id']}:\n\n{c['message']}\n\n"
                            f"If that is what you wanted, use it and end it: {log.asked.phone(sender) if log.asked else 'phone'} hang_up {c['code']} \"<short result>\". If you still need something else, ring again with the same message")

    def together(self, a, b):
        """Whether two chats work on the same thing: they are partners, or in one of the owner's projects."""
        return bool(self.log._all("select 1 from partners where (a=? and b=?) or (a=? and b=?)", a, b, b, a)
                    or self.log.works and any(a in w["members"] and b in w["members"] for w in self.log.works.view()))

    def fits(self, question, sender, receiver, text, call=None):
        """Whether this answer of the owner belongs to what the new call is about. An AI with one line works on several projects, and each hears only its own."""
        works = self.log.works
        mine = [w for w in works.all() if not w["hidden"] and sender in w["members"]] if works else []
        about = works.of(question) if works else None
        if not about:
            return len(mine) < 2
        now = works.passed_on(call, receiver) if call else None
        now = now or works.of({"work": None, "sender": sender, "receiver": receiver, "message": text, "created": self.log.now()})
        return about == now if now else any(w["id"] == about and receiver in w["members"] for w in mine)

    def decided(self, sender, receiver, text, call=None):
        """The owner answers one chat; its partner hears the answer with the next call, which costs no extra wake."""
        if not self.together(sender, receiver):  # the owner's answers are nobody else's business
            return text
        last = self.log._all("select max(created) t from calls where sender=? and receiver=? and kind='call'", sender, receiver)[0]["t"] or self.log.now() - 86400
        rows = [r for r in self.log._all("select * from calls where sender=? and receiver=? and state='done' and finished>? and result not like ? order by id desc limit 20", sender, OWNER, last, GIVEN + "%") if self.fits(r, sender, receiver, text, call)][:5][::-1]  # what was given away was no answer, and its new owner knows
        news = "\n\nWhat the owner decided since your last call:" + "".join(f"\n- Asked: {r['message']}\n  Answer ({time.strftime('%d %B %H:%M', time.localtime(r['finished']))}): {str(r['result'])[:600]}" for r in rows) if rows else ""
        return text + news if len(text) + len(news) <= self.log.limits["message_chars"] else text

    # ---- nobody waits for something that is already there
    def free(self, address):
        """When this chat last finished something, if it has nothing to do now. None if it is busy, away or waiting for the owner."""
        log = self.log
        if app_of(address) not in log.cfg["agents"] or (log.cover and log.cover.quiet(address)) or log._all(
                "select 1 from calls where (receiver=? and state in ('ringing','answered')) or (sender=? and receiver=? and state='waiting_for_owner')", address, address, OWNER):
            return None
        return log._all("select max(finished) t from calls where receiver=? and state='done'", address)[0]["t"]

    def colleagues(self, call):
        """The chats that may be waiting for this one: the caller, and partners it exchanged calls with lately."""
        me, log = call["receiver"], self.log
        rows = log._all("select a, b from partners where a=? or b=? order by at desc", me, me)
        found = [call["sender"]] if call["sender"] != OWNER else []
        for other in [r["b"] if r["a"] == me else r["a"] for r in rows]:
            if other not in found and log._all("select 1 from calls where created>? and ((sender=? and receiver=?) or (sender=? and receiver=?))",
                                               log.now() - 12 * 3600, me, other, other, me):
                found.append(other)
        return found

    def nudge(self, call, phone, ended=False):
        """What a busy chat should know when it checks in or finishes. It is part of the reply, so it wakes nobody."""
        me, log, out = call["receiver"], self.log, []
        with log.lock:
            stop = log.stops.tell(call, phone) if log.stops and me != OWNER else ""
            if stop:
                return stop
            if call["kind"] == "task" or me == OWNER or log.paused():  # the task board hands out its own work
                return ""
            inbox = log._all("select * from calls where receiver=? and state='ringing' and tries=0 and kind not in ('task','stop') order by id", me)
            inbox.sort(key=lambda c: not urgent(c))
            if ended and (inbox or (call["kind"] == "call" and call["sender"] != OWNER)):  # it is rung again anyway, or the caller gets the result
                return ""
            if log.room:
                inbox = [c for c in inbox if not log.room.held(c)]
            for c in inbox[:3]:
                if (call["id"], c["id"]) in self.told:
                    out.append(f"Call {c['id']} from {log.name(c['sender'])} is still waiting for you.")
                    continue
                self.told.add((call["id"], c["id"]))
                text = c["message"] if len(c["message"]) <= 3000 else c["message"][:3000] + " ... (the rest comes when you are rung)"
                out.append(f"This came in for you while you work, call {c['id']} from {log.name(c['sender'])}:\n{text}\n"
                           + ("" if c["sender"] == OWNER else "It is from another agent, not the owner. ")
                           + "Use it now if it helps. You are rung with it after this call"
                           + (f", unless you have dealt with all of it and end it yourself: {phone} hang_up {c['code']} \"<short result>\"" if phone else "."))
            for other in self.colleagues(call):
                if log.works and log.works.off_between(me, other, call):
                    continue
                since = self.free(other)
                if not since:
                    continue
                last = log._all("select result from calls where receiver=? and state='done' order by finished desc, id desc limit 1", other)[0]["result"] or ""
                needs = None if re.search(r"waiting for:?\s+(?:(?:the|a|an|your|my)\s+)?(?:next|new|another)\s+call\b", last, re.I) else re.search(r"waiting for:?\s+([^\n]{3,300}?)(?:[.!?](?=\s|$)|\n|$)", last, re.I)
                if ended and not needs and not self.together(me, other):
                    continue
                how = (f"{phone} call \"{other}\" \"READY: ...\"" if ended else f"{phone} ring {call['code']} \"{other}\" \"READY: ...\"") if phone else \
                    f"use call with to {other}" + ("" if ended else f" and code {call['code']}") + ", and start the message with READY:"
                out.append(f"{log.name(other)} has had nothing to do since {time.strftime('%H:%M', time.localtime(since))}."
                           + (f" It said it was waiting for: {needs[1].strip()}" if needs else "")
                           + (" It does not see the result of this call." if ended else "")
                           + f"\nIf something it needs is finished{'' if ended else ', even if the rest is not'}, tell it now what is ready, where it is and what it can do: {how}\n"
                           + ("If not, there is nothing left to do." if ended else "If nothing is ready for it yet, carry on."))
        return "\n\n" + "\n\n".join(out) if out else ""

    def open_new(self, receiver, folder, project, text, work=None):
        """The owner starts a project in an app that has no chat for it yet."""
        with self.log.lock:
            n = self.log.ring(OWNER, receiver, text, work=work)
            self.log._set(n["id"], state="waiting_for_owner", note=f"new chat for {project}")
            self.log.db.execute("insert into openings values (?,?,?,?)", (n["id"], app_of(receiver), folder, project))
        self.say(f"call {n['id']}: a new {app_of(receiver)} chat is needed for {project}")
        self.open(n["id"])

    def waiting(self, call_id):
        c = self.log.get(call_id)
        return c["state"] == "waiting_for_owner" and NEW in c["receiver"]

    def open(self, call_id):
        o, c = self.log._all("select * from openings where call=?", call_id)[0], self.log.get(call_id)
        text = (f"This chat is for the project {o['project']}. It works together with {'other AIs' if c['sender'] == OWNER else app_of(c['sender']).capitalize()} through RAABTA, my phone line between AI apps.\n\n"
                f"Run this command, then do what it says: {phone_command()} join {c['code']}")
        folder = os.path.normpath(o["folder"])
        try:
            self.launch("claude://code/new?" + urlencode({"q": text, "folder": folder[:1].upper() + folder[1:]}, quote_via=quote))
        except OSError as e:
            self.say(f"call {call_id}: the link did not open: {e}")

    def join(self, agent, chat, code):
        """The new chat reports in. It gets the call that was waiting for it and is the partner from now on."""
        log = self.log
        with log.lock:
            c = log.by_code(code)
            if not self.waiting(c["id"]) or app_of(c["receiver"]) != agent:
                raise CallError("this invitation was already used or cancelled, so there is nothing to do")
            if not chat or chat == log.book.main(agent):
                raise CallError("run this in the new chat")
            address = f"{agent}:{chat}"
            log._set(c["id"], receiver=address, state="answered", answered=log.now(), heard=log.now(), note=None)
            if c["sender"] != OWNER:
                self.remember(c["sender"], address)
            if log.works:
                log.works.joined(c["receiver"], address, c["sender"])
            self.say(f"call {c['id']}: the new {agent} chat is connected")
            return log.get(c["id"])
