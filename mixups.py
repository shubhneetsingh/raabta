"""Stops a call once when it looks like a mix-up: a message about one project for the chat of another, or a job that another chat is already doing.
The caller hears why and which chat fits, and may ring again if it was right. The owner's own messages are never looked at. No AI."""
import os
import re
from collections import Counter, defaultdict

from core import ADDED, HERE, OWNER, STOP, CallError, app_of

AGAIN, SURE = 600, 86400  # seconds: how long ringing again counts as "yes, I mean it", and how long that stays true
LATELY = 12 * 3600


def words(text):
    return [w for w in re.findall(r"[^\W_]+", str(text).replace("&", " and ")) if w.lower() != "and"]


def called(text):
    """Words written as a name, with a capital in the middle of a sentence, and words written small. Links, paths and file names are left out."""
    text = "".join(" . " if re.search(r"[\\/_]", w) else w for w in re.split(r"(\s+)", ADDED.split(str(text or ""))[0]))
    names, small, last = set(), set(), 0
    for m in re.finditer(r"[^\W\d_]+", text):
        between, last = text[last:m.start()], m.end()
        if len(m[0]) > 3:
            if m[0][0].islower():
                small.add(m[0])
            elif m[0][0].isupper() and m.start() and not re.search(r"[.!?:;\n•-]", between):
                names.add(m[0].lower())
    return names, small


def says(text, name, exact=False):
    """Whether a text has this name in it: "Star & Map" is also "star and map" and "star_map"."""
    a, b = (" " + " ".join(words(x)) + " " for x in (text, name))
    return bool(b.strip()) and (b in a if exact else b.lower() in a.lower())


def named(text, w):
    """Whether a text is about this project. Every AI names the switchboard and its folder when it uses it, so its own project counts only in front: "RAABTA: ..."."""
    if not w["folder"] or os.path.normcase(os.path.abspath(w["folder"])) != os.path.normcase(HERE):
        return says(text, w["name"])
    front = re.match(r"[^:\n]{1,60}:(?=\s)", str(text).strip())
    return bool(front) and any(says(front[0], x) for x in (w["name"], "Agent Switchboard", "DAEMON"))  # the older names


class Mixups:
    def __init__(self, works):
        self.works, self.log, self.fine, self.read = works, works.log, {}, {}  # fine: what the caller was told, and until when it goes through. read: the words of each call

    def check(self, sender, receiver, text):
        if sender == OWNER or ":" not in receiver or ":new-" in receiver or text.strip().upper().startswith("READY:"):
            return
        if STOP.search(text) and len(words(text)) <= 40:  # also to the chat that got the work by mistake
            return
        self.wrong_chat(sender, receiver, text)
        self.same_job(sender, receiver, text)

    def once(self, key, why):
        now, sure = self.log.now(), self.fine.get(key, 0)
        self.fine[key] = now + (SURE if sure > now else AGAIN)
        if sure <= now:
            self.works.say(f"a call from {self.log.name(key[1])} to {self.log.name(key[2])} was stopped once: {key[0]}")
            raise CallError(f"not sent: {why}")

    # ---- a message about another project
    def wrong_chat(self, sender, receiver, text):
        log, book = self.log, self.log.book
        chats = {c["address"]: c for c in book.everything()}
        me, works = chats.get(receiver), [w for w in self.works.all() if not w["hidden"]]
        mine = [w["name"] for w in works if receiver in w["members"]]
        own = mine + ([me["title"]] + ([] if mine else [me["project"]]) if me else [])
        if any(says(text, name) for name in own):
            return
        found = next(((w["name"], [m for m in w["members"] if m != sender and ":new-" not in m]) for w in works
                      if receiver not in w["members"] and len("".join(words(w["name"]))) > 3 and named(text, w)), None)
        if not found:  # a chat that is in no project, also one the owner kept out
            found = next(((c["title"], [c["address"]]) for c in [*book.chats(), *book.blocked()]
                          if c["agent"] == app_of(receiver) and c["address"] not in (sender, receiver) and self.telling(c["title"]) and says(text, c["title"], len(words(c["title"])) == 1)), None)
        if found and self.asked_about(sender, receiver, found[0]):
            return
        hint = None
        if not found and mine:
            found, hint = self.by_names(sender, receiver, text, works)
        if not found:
            return
        name, there = found
        same = [m for m in there if app_of(m) == app_of(receiver)]
        right = " or ".join(f'"{m}" ({log.name(m)})' if ":" in m else f'"{m}"' for m in same or there)
        out = {c["address"] for c in book.blocked()} & set(same or there)
        if out and log.gate and log._all(f"select 1 from knocks where state='no' and chat in ({','.join('?' * len(out))})", *out):
            tip = f"The owner does not want the chat for {name} on the switchboard. Don't give its work to another chat: leave it, or ask the owner. "
        else:
            tip = (f"For {name}, ring {right}. " if right else f"No other chat works on {name}. ") + (
                "That chat isn't on the switchboard yet, so the owner is asked first and your call goes out after their yes. " if out else "")
        app = app_of(receiver)
        if next((True for w in works if w["name"] == name and sender in w["members"] and app not in {app_of(m) for m in w["members"] + w["out"]}), False):
            tip = f'{app.capitalize()} has no chat in {name} yet: ring just "{app}", without a chat, and one joins by itself. '
        self.once((f"it is about {name}", sender, receiver), (f"this message names no project, but until now {hint} only came up in {name}, and " if hint else f"this message is about {name}, but ") + f"{log.name(receiver)} works on {mine[0] if mine else 'something else'}. {tip}"
                  "If it really is meant for this chat, ring it again with the same message")

    def by_names(self, sender, receiver, text, works):
        """The message names no project. But names of people, products and characters give it away when they only ever came up in another one."""
        here, came = {w["id"] for w in works if receiver in w["members"]}, self.came_up(works)
        names = {w.lower() for w in words(ADDED.split(text)[0]) if len(w) > 3} & (came["names"] | called(text)[0])
        own, other = 0, defaultdict(list)
        for n in names:
            where = came["in"].get(n, {})
            if set(where) <= here:
                own += bool(where)
            elif len(where) == 1:  # a word that comes up in several projects, such as the owner's name, says nothing
                other[next(iter(where))].append(n)
        for w in works:
            hits = sorted(other.get(w["id"], []))
            if len(hits) > own and (len(hits) > 1 or came["in"][hits[0]][w["id"]] > 2 and hits[0] not in came["small"]):  # one name alone has to be well known there, and not an everyday word
                shown = [next(x for x in words(text) if x.lower() == h) for h in hits[:3]]
                return (w["name"], [m for m in w["members"] if m != sender and ":new-" not in m]), " and ".join(shown)
        return None, None

    def came_up(self, works):
        """Which words came up in which project, in the last calls. Calls that failed teach nothing: they may have gone to the wrong chat."""
        out, names, small, about, read = defaultdict(Counter), set(), set(), {}, {}
        for c in self.log._all("select * from (select * from calls order by id desc limit 600) order by id"):
            key = (c["id"], bool(c["result"]))
            if key not in self.read:
                text = ADDED.split(c["message"])[0]
                a, b = called(text), called(c["result"])
                self.read[key] = " ".join(words(text)), {w.lower() for w in words(f"{text}\n{c['result'] or ''}") if len(w) > 3}, a[0] | b[0], a[1] | b[1]
            text, all_words, some, plain = read[key] = self.read[key]
            those = [w["id"] for w in works if named(text, w)]
            project = about.get(c["reply_to"]) if c["kind"] == "callback" else those[0] if len(those) == 1 else None if those else self.works.of(c, works)
            if c["state"] in ("failed", "missed"):
                project = None
            about[c["id"]] = project
            small |= plain
            if project:
                names |= some
                for w in all_words:
                    out[w][project] += 1
        self.read = read
        return {"in": out, "names": names, "small": small}

    @staticmethod
    def telling(title):
        """Whether a chat's title says enough to know it by."""
        w = words(title)
        return title != "Untitled chat" and (len(w) > 1 or bool(w) and len(w[0]) > 4)

    def asked_about(self, sender, receiver, name):
        """That chat brought it up itself, so this is the answer."""
        return any(says(ADDED.split(r["message"])[0], name) for r in
                   self.log._all("select message from calls where sender=? and receiver=? and kind='call' and created>?", receiver, sender, self.log.now() - LATELY))

    # ---- a job that somebody else has already
    def same_job(self, sender, receiver, text):
        """Two calls share words that are rare in all other calls. Nearly the same text for both is news for everybody, such as "stop for today", and always goes through."""
        log = self.log
        open_ = log._all("select * from calls where sender=? and receiver not in (?,?) and kind='call' and state in ('ringing','answered') and created>? order by id desc", sender, receiver, OWNER, log.now() - LATELY)
        if not open_ or STOP.search(text):
            return
        bag = lambda t: {w.lower() for w in words(ADDED.split(t)[0])}
        new, seen = bag(text), Counter()
        past = log._all("select message from calls where sender<>? and receiver<>? and kind='call' order by id desc limit 300", OWNER, OWNER)
        for r in past:
            seen.update(bag(r["message"]))
        for c in open_:
            old = bag(c["message"])
            both = new & old
            rare = [w for w in both if len(w) > 3 and w.isalpha() and seen[w] <= max(2, len(past) * .04)]
            if len(rare) >= 4 and len(both) < .6 * len(new | old):
                short = " ".join(c["message"].split())
                self.once((f"call {c['id']} looks like the same job", sender, receiver),
                          f"call {c['id']} to {log.name(c['receiver'])} is still open and looks like the same job: \"{short[:200]}{' ...' if len(short) > 200 else ''}\". Two chats would do the same work. "
                          f"If that chat does it, leave it out here. If it belongs here, first ring \"{c['receiver']}\" and tell it to stop that part. If these are different jobs, ring again with the same message")
