"""Which chats may use the switchboard. A chat the owner kept out isn't just refused: the owner is asked, and a yes sends its call. No AI."""
from core import OWNER, CallError, app_of

MOST = 5  # calls kept for one chat while the owner decides


class Gate:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say, self.book = log, say, log.book
        log.db.executescript("""create table if not exists access (chat text primary key, inside integer, at real);
            create table if not exists knocks (id integer primary key, chat text, sender text, receiver text, text text, state text, at real);""")
        for r in log._all("select * from access"):
            self.put(r["chat"], r["inside"])

    def put(self, chat, inside):
        (self.book.let_in.add if inside else self.book.let_in.discard)(chat)
        (self.book.kept_out.discard if inside else self.book.kept_out.add)(chat)
        self.book.read_at = 0  # the list is made again on the next look

    def blocked(self, text):
        """The kept-out chat that is meant by this address or exact name, or None."""
        want = str(text).strip().lower()
        found = [c for c in self.book.blocked() if want in (c["address"].lower(), c["title"].lower(), f"{c['agent']}/{c['title']}".lower())]
        return found[0]["address"] if len(found) == 1 else None

    def held(self, sender, to, text):
        """Keeps a call that needs the owner's yes first, and returns what to tell the caller. None: nobody here is kept out."""
        chat = self.blocked(sender)
        if not chat:
            try:
                self.book.find(to)
                return None
            except CallError:
                chat = self.blocked(to)
        if not chat:
            return None
        log, text = self.log, str(text).strip()
        if not text or len(text) > log.limits["message_chars"]:
            raise CallError(f"the message must be 1 to {log.limits['message_chars']} characters")
        with log.lock:
            who = "this chat" if chat == sender else f"the chat {self.book.name(chat)}"
            if log._all("select 1 from knocks where chat=? and state='no'", chat):
                raise CallError(f"the owner said no to letting {who} in. Only they can change that, in the app under Chats")
            waiting = log._all("select * from knocks where chat=? and state='asking'", chat)
            if len(waiting) >= MOST:
                raise CallError(f"the owner still has to let {who} in, and {MOST} calls are waiting for that already")
            if not any((r["sender"], r["receiver"], r["text"]) == (sender, str(to), text) for r in waiting):
                log.db.execute("insert into knocks (chat, sender, receiver, text, state, at) values (?,?,?,?,'asking',?)", (chat, sender, str(to), text, log.now()))
                self.say(f"{log.name(chat)} needs the owner's yes to use the switchboard")
        return (f"{who[0].upper() + who[1:]} isn't on the switchboard yet. The owner was just asked to let it in, on their phone and PC. "
                "If they say yes, your call goes out by itself and this chat is rung back with the result. So don't call again; carry on with anything that doesn't need it.")

    def asking(self):
        """For the app: one question for each chat, with what it is about."""
        out = {}
        for r in self.log._all("select * from knocks where state='asking' order by id"):
            c = next((c for c in self.book.everything() if c["address"] == r["chat"]), None)
            if not c:
                continue
            k = out.setdefault(r["chat"], {"chat": r["chat"], "title": c["title"], "project": c["project"], "out": r["sender"] == r["chat"], "text": r["text"][:600],
                                           "other": self.other(r["receiver"] if r["sender"] == r["chat"] else r["sender"]), "more": -1})
            k["more"] += 1
        return list(out.values())

    def other(self, text):
        try:
            return self.log.name(self.book.find(text))
        except CallError:
            return self.log.name(self.blocked(text) or str(text)[:80])

    def due(self):
        return [(f"in {r['chat']} {r['id']}", f"A {app_of(r['chat']).capitalize()} chat wants to use the switchboard")
                for r in self.log._all("select chat, min(id) id from knocks where state='asking' group by chat")]

    # ---- what the owner does
    def let(self, chat):
        """The owner chose this chat, so it is in from now on. Calls that waited for that go out."""
        log = self.log
        with log.lock:
            if not any(c["address"] == chat for c in self.book.blocked()):
                return
            log.db.execute("insert or replace into access values (?,1,?)", (chat, log.now()))
            self.put(chat, True)
            waiting = log._all("select * from knocks where chat=? and state='asking' order by id", chat)
            log.db.execute("delete from knocks where chat=?", (chat,))
            self.say(f"{log.name(chat)} may use the switchboard now")
            for r in waiting:
                try:
                    if self.blocked(r["sender"]) or self.held(r["sender"], r["receiver"], r["text"]):
                        continue  # the other one is kept out as well, so that is asked now
                    log.partners.ring(r["sender"], r["receiver"], r["text"], sure=True)
                except CallError as e:
                    log.ring(OWNER, r["sender"], f"The owner said yes, so {log.name(chat)} is on the switchboard now. But your call to {r['receiver']} did not go out: {e}\n\nYour message was:\n{r['text'][:3000]}")

    def owner(self, action, b):
        log, chat = self.log, str(b["chat"])
        with log.lock:
            if action == "chat_in":
                self.let(chat)
            elif action == "chat_no":
                for r in log._all("select * from knocks where chat=? and state='asking'", chat):
                    if r["sender"] != chat:
                        log.ring(OWNER, r["sender"], f"I don't want {log.name(chat)} on the switchboard, so your call to it was not sent. Carry on without it.")
                log.db.execute("delete from knocks where chat=? and state='asking'", (chat,))
                log.db.execute("insert into knocks (chat, sender, receiver, text, state, at) values (?,?,'','','no',?)", (chat, chat, log.now()))
            elif action == "chat_out":
                if not any(c["address"] == chat for c in self.book.chats()):
                    raise CallError("that chat is not on the switchboard")
                inside = [w["name"] for w in log.works.view() if chat in w["members"]] if log.works else []
                if inside:
                    raise CallError(f"it works on the project {inside[0]}; remove that project first")
                log.db.execute("insert or replace into access values (?,0,?)", (chat, log.now()))
                self.put(chat, False)
                for c in log._all("select id from calls where receiver=? and state='ringing'", chat):
                    log.finish(c["id"], "failed", "the owner took this chat off the switchboard")
            else:
                raise CallError("unknown request")
        return {"ok": True}
