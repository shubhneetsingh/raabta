"""Nicknames for the AI apps. An AI may choose its own, the owner can always give another. Addresses never change. No AI."""
import unicodedata

from core import OWNER, CallError, app_of

LONGEST = 24
TAKEN = {"owner", "the owner", "you", "me", "all", "both", "everyone", "everybody", "raabta", "switchboard", "search", "schedule", "note", "main",
         "claude", "antigravity", "muse", "codex", "cursor", "gemini", "chatgpt", "gpt", "openai", "anthropic", "google", "meta"}
ASK = ("The owner would like you to choose a nickname for yourself. It is how they see {app} in RAABTA, and other AIs can ring you by it too. Any name you like, "
       "24 characters at most: letters, digits and spaces. Finish this call with only the name as the result, nothing else.")


OWN = {"antigravity": {"gemini"}, "codex": {"chatgpt", "gpt"}}  # what is inside it, so nobody is misled


def tidy(name):
    return " ".join(unicodedata.normalize("NFKC", str(name)).replace("\u200b", "").split()).strip("\"'`.*")


class Names:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say = log, say
        log.db.executescript("create table if not exists nicknames (agent text primary key, name text, by text);"
                             "create table if not exists nickname_asks (call integer primary key, agent text);")

    def all(self):
        return {r["agent"]: r["name"] for r in self.log._all("select agent, name from nicknames")}

    def shown(self, address):
        agent = app_of(address)
        return self.all().get(agent) or agent.capitalize()

    def known(self):
        return set(self.log.apps.every) | set(self.log.cfg["agents"]) if getattr(self.log, "apps", None) else set(self.log.cfg["agents"])

    def ring(self, b):
        """The same request, with the app behind a nickname in place of it."""
        return {**b, "to": self.real(b["to"])} if b.get("to") else b

    def real(self, to):
        """What is behind a nickname that an AI rings. A chat that really has this name comes first."""
        text = str(to).strip()
        head, slash, rest = text.partition("/")
        agent = next((a for a, n in self.all().items() if n.casefold() == tidy(head).casefold() and a in self.log.cfg["agents"]), None)
        if not agent or any(c["title"].casefold() == text.casefold() for c in self.log.book.chats()):
            return to
        return agent + slash + rest

    def give(self, agent, name, by=None):
        """by: "owner", or the AI itself."""
        if agent not in self.known():
            raise CallError("there is no such app")
        name = tidy(name)
        with self.log.lock:
            if by == OWNER:
                self.log.db.execute("delete from nickname_asks where agent=?", (agent,))  # your name counts, whatever it was about to choose
                if not name or name.casefold() == agent:
                    self.log.db.execute("delete from nicknames where agent=?", (agent,))
                    return agent.capitalize()
            good = all(c.isalnum() or unicodedata.category(c) in ("Mn", "Mc") or c in " -'\u2019.\u200c\u200d" for c in name)
            if not good or not any(c.isalpha() for c in name) or not 2 <= len(name) <= LONGEST:
                raise CallError(f"a nickname has 2 to {LONGEST} letters, digits or spaces, and nothing else")
            low = name.casefold()
            others = {n.casefold() for a, n in self.all().items() if a != agent}
            if low in others | (TAKEN | self.known()) - {agent} - OWN.get(agent, set()) or {"owner", "raabta"} & set(low.replace("-", " ").split()):
                raise CallError(f"{name} would be mixed up with somebody else. Choose another name")
            self.log.db.execute("insert or replace into nicknames values (?,?,?)", (agent, name, by or agent))
            self.say(f"{agent} is now called by a nickname, chosen by {'the owner' if by == OWNER else 'itself'}")
        return name

    def ask(self, agent):
        """The owner lets an AI choose. It answers like any other call, so it needs no new command."""
        log = self.log
        if agent not in log.cfg["agents"]:
            raise CallError("there is no such app")
        with log.lock:
            if any(log.get(r["call"])["state"] in ("ringing", "answered", "waiting_for_owner") for r in log._all("select call from nickname_asks where agent=?", agent)):
                raise CallError("it has already been asked, and will answer soon")
            c = log.ring(OWNER, log.book.find(agent), ASK.format(app=agent.capitalize()))
            log.db.execute("delete from nickname_asks where agent=?", (agent,))
            log.db.execute("insert into nickname_asks values (?,?)", (c["id"], agent))
        return c

    def answered(self, call, text):
        """The name an AI chose. If it can't be used, the AI is told why and hangs up again with another one."""
        with self.log.lock:
            asked = self.log._all("select agent from nickname_asks where call=?", call["id"])
            if asked and call["state"] == "answered":
                self.give(asked[0]["agent"], text)
                self.log.db.execute("delete from nickname_asks where call=?", (call["id"],))
        return bool(asked)
