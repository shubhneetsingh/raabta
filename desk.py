"""One place for everything the owner wants: RAABTA finds the project and the AI by itself, and asks with buttons only if it isn't sure.
It can also let the AIs decide small steps themselves, if the owner switches that on. No AI."""
import json
import re

from core import OWNER, CallError, app_of
from mixups import says, words

NEW = ":new-"
KEPT, MOST = 7 * 86400, 20  # how long a message waits for its project, and how many can wait
ROW, LATELY = 3, 12 * 3600  # so many questions in a row an AI decides itself before the owner sees one again

# ---- which questions are only a small step. What isn't known to be small goes to the owner
START = r"(?:should i|shall i|can i|may i|want me to|do you want me to|would you like me to|kya main|kya mein)"
SMALL = re.compile(rf"^(?:[^?]*[.!:]\s+|[^?.!]{{0,60}}, )?{START}\s+(?:now |then |also |first |next |abhi )?(?:test|check|look|continue|carry on|go on|go ahead|start|begin|build|write|draft|fix|try|compare|measure)\b[^?]*\?$"
                   r"|^[^?]{0,80}\b(?:shuru|test|check|theek|fix)\s+kar(?:u|un|oon|du|dun|doon)\s*\?$", re.I)
BIG = re.compile(r"\b(?:publish\w*|publi[ck]\w*|live|online|deploy\w*|releas\w*|upload\w*|post(?:s|ed|ing)?|send\w*|sent|share\w*|e-?mail\w*|messages?|invit\w*|delet\w*|remov\w*|eras\w*|wip\w*|reset\w*|overwrit\w*|replac\w*|drop\w*|clean\w*|clear\w*|mov(?:e|es|ing)|renam\w*"
                 r"|pay\w*|paid|buy\w*|bought|purchas\w*|order\w*|money|cost\w*|pric\w*|credits?|subscri\w*|billing|bank\w*|free plan|passwords?|sign\w*|log(?:ged|ging)? ?in|logins?|(?:api )?keys?|tokens?|secrets?|accounts?|permissions?|allow\w*|access|admin\w*|securit\w*|rights?"
                 r"|install\w*|uninstall\w*|download\w*|licen[cs]e\w*|legal|contract\w*|push\w*|merg\w*|commit\w*|github|vercel|netlify|supabase|cloudflare|databases?|migrat\w*|servers?|hosting|domains?|customers?|clients?|users?|real|production"
                 r"|restart\w*|reboot\w*|shut\w*|turn(?:s|ed|ing)? (?:on|off)|switch\w*|power|laptop|pc|computer|windows|remote|settings?|schedul\w*|hourly|daily|every|youtube|instagram|insta|facebook|whatsapp|telegram"
                 r"|paisa|paise|kharid\w*|khareed\w*|hata\w*|mita\w*|daal\w*|dal|bhej\w*|band|chalu)\b", re.I)
SELF = "RAABTA answers this, not the owner."
ANSWER = (SELF + " The owner has switched on that you decide small steps yourself. If this belongs to what they already asked for, choose what you think is best and carry on now, without asking again. "
          "If it is new work they did not ask for, leave it and end with what is finished. This is no yes for publishing or changing anything live, deleting or overwriting for good, money, passwords, accounts, installing, settings, "
          "or sending something to people: ask the owner about those with ask_owner.")
ABOUT = ("The owner has switched on that you decide small steps yourself: test, fix and go on with what they asked for without asking. Ask before publishing or changing anything live, deleting for good, money, passwords, accounts, installing, settings or sending "
         "something to people, and when only their taste can decide.")


def small(text):
    """Whether a question only asks for a go-ahead for a small step. Files that belong to it are not read as words."""
    text = re.sub(r"\S*[\\/]\S*", " ", str(text))
    question = " ".join(re.split(r"\n\s*\n", text.strip())[0].split())
    return bool(SMALL.search(question)) and not re.search(r"\b(?:or|ya)\b", question, re.I) and not BIG.search(text)  # "this or that?" is a matter of taste


class Desk:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say = log, say
        with log.lock:
            log.db.execute("create table if not exists desk (id integer primary key, text text, works text, at real)")

    # ---- small steps
    def decide(self, on=None):
        if on is not None:
            with self.log.lock:
                self.log.db.execute("insert or replace into settings values ('decide', ?)", ("1" if on else "0",))
            self.say(f"small steps: {'the AIs decide' if on else 'the owner is asked'}")
        rows = self.log._all("select value from settings where name='decide'")
        return bool(rows) and rows[0]["value"] == "1"

    def about_small(self, call):
        """What an AI hears with its work, so that it doesn't even ask."""
        return ABOUT if call["kind"] in ("call", "task") and call["receiver"] != OWNER and self.decide() else ""

    def answer(self, call):
        """Answers a question from a chat in the place of the owner, if it is only a small step. True if it did."""
        if not self.decide() or not small(call["message"]) or self.log.paused():
            return False
        who = call["sender"]
        last = self.log._all("select * from calls where id<>? and created>? and ((sender=? and receiver=? and state='done') or (sender=? and receiver=? and kind='call')) order by id desc limit ?",
                             call["id"], self.log.now() - LATELY, who, OWNER, OWNER, who, ROW)
        if len(last) == ROW and all(str(c["result"]).startswith(SELF) for c in last):
            return False  # it may be going round in circles
        self.log.finish(call["id"], "done", ANSWER)
        self.say(f"call {call['id']}: a small step, {self.log.name(who)} decides itself")
        return True

    # ---- where a message belongs
    def works(self):
        """The projects a message can go to, the one used last first."""
        works = [w for w in self.log.works.all() if not w["hidden"] and self.free(w)] if self.log.works else []
        used = {}
        for c in self.log._all("select * from calls where sender=? or receiver=? order by id desc limit 200", OWNER, OWNER):
            used.setdefault(self.log.works.of(c, works), c["id"])
        return sorted(works, key=lambda w: -used.get(w["id"], 0))

    def free(self, w):
        return [m for m in w["members"] if NEW not in m and app_of(m) not in w["off"] and app_of(m) in self.log.cfg["agents"]]

    def called(self, text):
        """The AI a message speaks to: "Muse, ...", "tell Muse ...". Only being mentioned doesn't count."""
        names = {}
        for a in self.log.cfg["agents"]:
            names[a.casefold()] = names[self.log.nickname(a).casefold()] = a
        some = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        m = re.match(rf"\W*(?:(?:hey|hi|ok|okay|please)\W+)*(?:(?:tell|ask|let)\s+)?({some})(?!['’\w])", text.casefold())
        return names[m[1]] if m else None

    def about(self, text, works):
        """The project a message is about, or None. Its name counts first, then words that only ever came up in one project."""
        named = [w for w in works if says(text, w["name"])]
        named = [w for w in named if not any(v is not w and len(v["name"]) > len(w["name"]) and says(v["name"], w["name"]) for v in named)]
        if named:
            return named[0] if len(named) == 1 else None
        if len(works) == 1:
            return works[0]
        parts = [w for w in works if {x.lower() for x in words(w["name"].replace("_", " ")) if len(x) > 2} & {x.lower() for x in words(text)}]  # "the shop" is enough for "my_shop_v2"
        if parts:
            return parts[0] if len(parts) == 1 else None
        came, hits, here = self.log.works.mixups.came_up(self.log.works.all()), {}, {w["id"]: w for w in works}
        for n in {w.lower() for w in words(text) if len(w) > 3} & came["names"] - came["small"]:
            where = came["in"].get(n, {})
            if len(where) == 1 and sum(where.values()) > 1:
                hits.setdefault(next(iter(where)), set()).add(n)
        return here.get(next(iter(hits))) if len(hits) == 1 and len(next(iter(hits.values()))) > 1 else None

    def who(self, w, agent=None):
        """Who gets it: the AI you speak to, then the lead, then one that is free. An AI outside this PC comes last, because it can't see the files."""
        there, log = self.free(w), self.log
        if agent:
            return next((m for m in there if app_of(m) == agent), None)
        busy = {c["receiver"] for c in log._all("select receiver from calls where state in ('ringing','answered')")}
        away = lambda m: bool(log.cover and log.cover.quiet(m)) or bool(log.asked and (log.asked.spent(m) or log.asked.at_work(m)))
        order = sorted(there, key=lambda m: (m in busy or away(m), ":" not in m))
        return w["lead"] if w["lead"] in there and not (log.cover and log.cover.quiet(w["lead"])) else order[0] if order else None

    # ---- the owner's box
    def tell(self, text, ring):
        """ring: sends it like every other message of the owner."""
        text = str(text).strip()
        if not text or len(text) > self.log.limits["message_chars"]:
            raise CallError(f"write 1 to {self.log.limits['message_chars']} characters")
        works, agent = self.works(), self.called(text)
        if not works:
            raise CallError("start a project first, then your AIs can work on it")
        fits = [w for w in works if self.who(w, agent)]
        w = self.about(text, works) or (fits[0] if len(fits) == 1 else None)  # an AI that is in one project only is enough
        if w:
            return self.send(w, agent, text, ring)
        with self.log.lock:
            self.log.db.execute("delete from desk where at<?", (self.log.now() - KEPT,))
            if self.log._all("select count(*) n from desk")[0]["n"] >= MOST:
                raise CallError("first choose a project for the messages that wait on Home")
            n = self.log.db.execute("insert into desk (text, works, at) values (?,?,?)", (text, json.dumps([w["id"] for w in fits or works]), self.log.now())).lastrowid
        return {"unsure": n}

    def send(self, w, agent, text, ring):
        to = self.who(w, agent) or self.who(w)
        if not to:
            raise CallError("no AI is on in this project. Switch one on first")
        n = ring({"to": [to], "text": text, "work": w["id"]})["id"]
        self.say(f"call {n}: the owner's message goes to {self.log.name(to)} in {w['name']}")
        return {"id": n, "work": w["id"], "to": to}

    def owner(self, action, b, ring):
        if action == "desk_tell":
            return self.tell(b["text"], ring)
        with self.log.lock:
            rows = self.log._all("select * from desk where id=?", int(b["id"]))
            if not rows:
                raise CallError("this message was already sent")
            if action == "desk_drop":
                out = {"ok": True}
            elif action == "desk_to":
                w = next((w for w in self.works() if w["id"] == int(b["work"])), None)
                if not w:
                    raise CallError("this project is no longer there")
                out = self.send(w, self.called(rows[0]["text"]), rows[0]["text"], ring)
            else:
                raise CallError("unknown request")
            self.log.db.execute("delete from desk where id=?", (rows[0]["id"],))
        return out

    def view(self):
        there = {w["id"] for w in self.works()} if self.log._all("select 1 from desk limit 1") else set()
        return [{"id": r["id"], "text": r["text"][:600], "works": [w for w in json.loads(r["works"]) if w in there], "at": r["at"]} for r in self.log._all("select * from desk where at>=? order by id", self.log.now() - KEPT)]

    def due(self):
        """Only for a message that came in later, when nobody looks at the app any more."""
        return [(f"desk {r['id']}", "Which project is your message for?") for r in self.log._all("select id from desk where at between ? and ?", self.log.now() - KEPT, self.log.now() - 60)]
