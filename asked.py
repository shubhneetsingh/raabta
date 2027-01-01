"""Questions an AI asks only in its own chat on the PC. They go to the owner's phone too, and the answer rings that chat back.

A question sent through RAABTA is often repeated in the chat. Once the owner has typed there, it is closed here as well.
An answer given where RAABTA can't look, such as in Muse's app, is told by the AI that got it. The same question from a second AI is not sent.

Reads the last lines of the transcripts both apps keep on this PC. It never changes them and uses no AI.

It also sees when Claude waits for the owner to press Allow: the step is in the transcript, but the line that it started is not."""
import glob
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta

from core import ADDED, GIVEN, HELLO, OWNER, CallError, app_of, phone_command
from show import mentions

TAIL = 1_500_000  # bytes; enough for the end of a turn
BACK = 20_000_000  # bytes: how far a first look for a typed answer goes back
WAIT = 60  # seconds: an owner who is sitting there answers in the chat
RECENT = 24 * 3600  # only chats that used RAABTA lately
LATE = 1800  # seconds: a question that a next call pushed out of sight is still sent for this long
ASIDE = 120  # seconds: after this an AI hears that its question is still open
RUNNING, UNKNOWN = "running", "unknown"
TOLD = "answered in the chat"
QUIET = ("Agent", "Task", "AskUserQuestion", "Monitor")  # these can take long without a line that they started
WISH = {"Bash": "Run a command", "PowerShell": "Run a command", "Write": "Write a file", "Edit": "Change a file", "NotebookEdit": "Change a file", "Read": "Read a file", "WebFetch": "Open a web page", "ExitPlanMode": "Show you its plan"}


NEWS = 3  # how often a chat is asked about one open question
OPEN = ("ringing", "answered", "waiting_for_owner")
DECIDED = re.compile(r"\bowner\b[^.!?\n]{0,160}\b(?:approv\w*|final\w*|cho(?:se|sen|oses)|decided|confirm\w*|reject\w*|said|says|told|picked|wants|answered|agreed|kaha|keh\w*|bola|boli|chuna|chun|haan|pasand|manzoor|theek)\b", re.I)


COMMON = set("""about after again also already answer antigravity before build called change claude could does done from give have here into just like look make mine more muse myself need needs next only open other
    owner over please raabta same shall should start still take than that their them then there these they this want what when where which while will with would your yours
    abhi aapka aapke aapki aapko aisa apna apne bataye chahiye chahte haan hain hona isko iska iske kaise karna karne karo karu karun kaunsa kaunsi kiya kya liye main mera mere mujhe nahi unko usko wala wale yahan""".split())


def telling(text):
    return set(re.findall(r"[^\W\d_]{4,}", str(text).lower())) - COMMON


def alike(a, b, least=1):
    """Whether two questions are probably the same one: they share most of their telling words. "Part 1?" and "Part 2?" are two."""
    one, two = (set(re.findall(r"\d+", str(t))) for t in (a, b))
    if one and two and not one & two:
        return False
    a, b = telling(a), telling(b)
    both = len(a & b)
    return both >= least and (both >= 3 or 2 * both > min(len(a), len(b)))


def rows(path):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - TAIL))
        lines = f.read().split(b"\n")
    if size > TAIL:
        lines = lines[1:]  # the first one is cut
    if lines and lines[-1].strip():
        raise ValueError("a line is being written")
    return [json.loads(line) for line in lines if line.strip()]


def at(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def made(texts):
    """Pictures, videos and sounds that belong to a question, one on each line. The app shows them with it."""
    paths = list(dict.fromkeys(p for t in texts for _, _, p in mentions(t)))
    return "\n".join(paths[-4:])


def plain(text):
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+", " ", re.sub(r"[*`#]+", "", text)).strip()


def last_question(text):
    """The question a message ends with, or None."""
    parts = [p.strip() for p in re.split(r"\n\s*\n|\n(?=\s*(?:[-*]|\d+\.)\s)", re.sub(r"`✶ Insight.*?`─+`", "", text, flags=re.S)) if p.strip()]
    end = plain(parts[-1]) if parts else ""
    if not end.endswith("?") or "?" not in HELLO.sub("", end):  # "How can I help you today?" is only being polite
        return None
    return end if len(end) <= 400 else end[-400:].split(". ", 1)[-1]


YES = r"(?:yes|ok(?:ay)?|answer|approval|confirmation|go-ahead)"
HERE = r"(?:here|in (?:this|my own|my) chat)"
TYPED = re.compile(rf"\btype\b[^.!?\n]{{0,20}}\b{YES}\b[^.!?\n]{{0,40}}\b{HERE}\b|\b{YES}\b[^.!?\n]{{0,30}}\btyped\b[^.!?\n]{{0,20}}\b{HERE}\b", re.I)  # only the owner's own words in that chat count for this step
ELSE = re.compile(r"^[^.!?\n]*\bor\b[^.!?\n]{0,30}\b(?:raabta|phone|app)\b", re.I)  # "here or in RAABTA": a button counts as well


def claude(all_rows):
    """What the chat's last turn left open: (key, ended, started, question, about it, choices, answer it there), or RUNNING or UNKNOWN."""
    talk = [r for r in all_rows if r.get("type") in ("user", "assistant") and not r.get("isSidechain") and (not r.get("isMeta") or r.get("origin"))]  # a call passed on by the operator is marked as meta, but it does begin a new turn
    if not talk:
        return UNKNOWN
    last, uses, started = talk[-1], [], None
    for r in reversed(talk):
        content = r["message"]["content"]
        parts = content if isinstance(content, list) else [{"type": "text"}]
        if r["type"] == "user" and any(p.get("type") == "text" for p in parts):
            started = at(r["timestamp"])
            break
        if r["type"] == "assistant" and r["message"].get("stop_reason") == "end_turn" and r["message"].get("id") != last["message"].get("id") and r is not last:
            started = at(r["timestamp"])  # the turn before this one: its questions are not asked again
            break
        uses += [p for p in parts if p.get("type") == "tool_use"]
    if last["type"] != "assistant":
        return RUNNING
    content = last["message"]["content"]
    for p in content if isinstance(content, list) else []:
        if p.get("type") == "tool_use" and p["name"] == "AskUserQuestion":  # the chat stands still until it is answered there
            asks = " ".join(plain(q.get("question", "")) for q in p["input"].get("questions", []))
            return p["id"], at(last["timestamp"]), started, asks[:400] or "It asks you to choose something", "", [], True
    if last.get("isApiErrorMessage"):  # no usage left, or a server problem: it stands still
        return last["uuid"], at(last["timestamp"]), started, None, "", [], False
    if last["message"].get("stop_reason") != "end_turn":
        return RUNNING
    key, ended = last["uuid"], at(last["timestamp"])
    shown = [f for p in reversed(uses) if p["name"].endswith("SendUserFile") for f in p["input"].get("files") or [] if isinstance(f, str)]
    text = "\n\n".join(p["text"] for p in content if p.get("type") == "text") if isinstance(content, list) else str(content)
    files = made([*shown, text])
    shown_box = next((p for p in uses if p["name"].endswith("__wrap_up")), None)  # the app's own box with a question and buttons
    box = shown_box["input"] if shown_box else {}
    if box.get("ask"):
        labels = [str(a["label"])[:60] for a in box.get("actions") or [] if isinstance(a, dict) and a.get("label")]
        return shown_box.get("id") or key, ended, started, plain(str(box["ask"]))[:400], "\n\n".join(x for x in (plain(str(box.get("recap") or ""))[:500], files) if x), labels[:4], False
    said, only = plain(text), None
    for only in TYPED.finditer(said):
        if not ELSE.match(said[only.end():]):
            break
    else:
        only = None
    if only:  # a button on the phone would not count, so none is shown
        return key, ended, started, last_question(text) or "It needs your yes before it goes on", "\n\n".join(x for x in (plain(text)[:900], files) if x), [], "typed"  # the owner has to see what the step is
    return key, ended, started, last_question(text), files, [], False


def allow(all_rows):
    """The step that waits for the owner's Allow: (id, since, what it wants), or None."""
    begun = {r.get("toolUseId") for r in all_rows if r.get("type") == "call-started"}
    steps, done, since = [], set(), 0
    for r in all_rows:
        content = r["message"]["content"] if r.get("type") in ("user", "assistant") and not r.get("isSidechain") else None
        if not isinstance(content, list):
            steps = [] if content else steps
            continue
        if r["type"] == "user" and any(p.get("type") == "text" for p in content):
            steps = []  # the owner or another chat wrote something new
        for p in content:
            if p.get("type") == "tool_use":
                steps.append(p)
            elif p.get("type") == "tool_result":
                done.add(p.get("tool_use_id"))
        since = at(r["timestamp"])
    steps = [p for p in steps if p["id"] not in done and p["name"] not in QUIET]
    if not begun or not steps or any(p["id"] in begun for p in steps):  # an old version that doesn't tell, nothing open, or it is working
        return None
    name, given = steps[0]["name"], steps[0].get("input") or {}
    what = given.get("description") or WISH.get(name) or "Use " + name.split("__")[-1].replace("_", " ")
    path = given.get("file_path") if name in ("Write", "Edit", "Read", "NotebookEdit") else None
    return steps[0]["id"], since, plain(str(what))[:200] + (f": {os.path.basename(path)}" if path else "")


def antigravity(all_rows):
    if not all_rows:
        return UNKNOWN
    last = all_rows[-1]
    if last.get("source") != "MODEL" or last.get("type") != "PLANNER_RESPONSE" or last.get("status") != "DONE" or last.get("tool_calls") or not last.get("content"):
        return RUNNING
    started = next((at(r["created_at"]) for r in reversed(all_rows) if str(r.get("source", "")).startswith("USER")), None)
    return str(last["step_index"]), at(last["created_at"]), started, last_question(last["content"]), made([last["content"]]), [], False


RESETS = re.compile(r"resets (?:at )?(\d{1,2})(?::(\d\d))?\s*([ap])m", re.I)  # Claude: "You've hit your 5-hour limit, resets 3:10pm"
RESETS_IN = re.compile(r"Resets in (?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", re.I)  # Antigravity: "Individual quota reached. Resets in 1h24m43s"
OURS = 2 * 3600  # how long a program that a chat started counts as its work


def back_at(text, when):
    """When the usage is back, or 0 if the message doesn't say it in a way we know."""
    m = RESETS.search(text)
    if m and int(m[1]) <= 12:
        said = datetime.fromtimestamp(when)
        t = said.replace(hour=int(m[1]) % 12 + (12 if m[3].lower() == "p" else 0), minute=int(m[2] or 0), second=0, microsecond=0)
        return (t if t > said else t + timedelta(days=1)).timestamp()
    m = RESETS_IN.search(text)
    return when + sum(int(n or 0) * s for n, s in zip(m.groups(), (86400, 3600, 60, 1))) if m and any(m.groups()) else 0


def pulse(agent, all_rows):
    """Signs of life: when the chat last did something and last got an answer from its AI, whether its usage ran out, and which programs it waits for."""
    out = {"at": 0, "ok": 0, "spent": None, "error": False, "programs": []}
    if agent == "antigravity":
        for r in all_rows:
            when = at(r["created_at"])
            if r.get("type") == "ERROR_MESSAGE":
                text = str(r.get("content") or r.get("error") or "")
                out["error"], out["spent"] = True, (when, back_at(text, when)) if "quota" in text.lower() else None
            elif r.get("source") == "MODEL":
                out.update(at=when, ok=when, error=False, spent=None)
        return out
    programs = {}
    for r in all_rows:
        kind = r.get("type")
        if kind in ("queue-operation", "attachment", "user"):
            text = str(r.get("content") or (r.get("attachment") or {}).get("prompt") or (r.get("message") or {}).get("content") or "")
            for name in re.findall(r"<task-id>([\w-]+)</task-id>", text):
                programs.pop(name, None)
        if kind not in ("user", "assistant") or r.get("isMeta"):
            continue
        when = at(r["timestamp"])
        if r.get("isSidechain"):  # a helper of this chat
            out["at"] = max(out["at"], when)
        elif kind == "user":
            out["at"] = max(out["at"], when)
            done = r.get("toolUseResult")
            name = isinstance(done, dict) and (done.get("backgroundTaskId") or done.get("status") == "async_launched" and done.get("agentId"))
            if name:
                programs[name] = when
            elif isinstance(done, dict) and str(done.get("message", "")).startswith("Successfully stopped"):  # the chat stopped its program itself, and nothing else tells
                programs.pop(done.get("task_id"), None)
        elif r.get("isApiErrorMessage"):
            content = r["message"]["content"]
            text = content if isinstance(content, str) else " ".join(p.get("text", "") for p in content)
            out["error"], out["spent"] = True, (when, back_at(text, when)) if r.get("error") == "rate_limit" else None
        else:
            out.update(at=max(out["at"], when), ok=when, error=False, spent=None)
    out["programs"] = list(programs.values())
    return out


def bare(text):
    """Antigravity keeps the words it gives to a tool in quotes."""
    text = str(text or "").strip()
    try:
        return str(json.loads(text)) if text[:1] == '"' else text
    except ValueError:
        return text.strip('"')


SKIP = ("update_plan", "wrap_up", "ToolSearch", "update_steps", "manage_task", "TodoWrite")
READS = {"read_file": "Read", "edit_file": "Change", "write_file": "Write", "run_command": "Run a command", "search_web": "Search the web", "invoke_subagent": "Give a part to a helper"}


def steps(agent, all_rows):
    """What a chat did lately, in its own words: [when, text, whether it said it]. Commands and code are left out."""
    out = []

    def add(when, text, said=False):
        text = plain(str(text or ""))[:500 if said else 160]
        if text and (not out or out[-1][1] != text):
            out.append([when, text, said])
    for r in all_rows:
        if agent == "antigravity":
            if r.get("source") == "MODEL" and r.get("type") == "PLANNER_RESPONSE":
                when = at(r["created_at"])
                add(when, r.get("content"), True)
                for t in r.get("tool_calls") or []:
                    given, name = t.get("args") or {}, t.get("name", "")
                    path = os.path.basename(bare(given.get("Path") or given.get("path")).replace("\\", "/"))
                    if name not in SKIP:
                        add(when, bare(given.get("focus") or given.get("toolSummary")) or (READS.get(name) or "Use " + name.replace("_", " ")) + (f" {path}" if path else ""))
            continue
        if r.get("type") != "assistant" or r.get("isSidechain") or r.get("isMeta") or not isinstance(r["message"]["content"], list):
            continue
        when = at(r["timestamp"])
        for p in r["message"]["content"]:
            if p.get("type") == "text":
                add(when, re.sub(r"`✶ Insight.*?`─+`", "", p["text"], flags=re.S), True)
            elif p.get("type") == "tool_use":
                name, given = p["name"].split("__")[-1], p.get("input") or {}
                if "browser" in p["name"].lower() or "chrome" in p["name"]:
                    add(when, "Use the browser")
                elif name not in SKIP and (given.get("description") or name not in ("Bash", "PowerShell")):  # a command without words says nothing
                    path = os.path.basename(str(given.get("file_path") or "").replace("\\", "/"))
                    add(when, given.get("description") or (WISH.get(name) or "Use " + name.replace("_", " ")) + (f" {path}" if path else ""))
    return out[-14:]


def plan_of(path):
    """The task list a Claude chat keeps while it works. It is often sent long ago, so more of the file is read, but only the lines that matter."""
    plan = []
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 6_000_000))
        lines = [x for x in f.read().split(b"\n")[:-1] if b"update_plan" in x or b'"end_turn"' in x]
    for line in lines:
        try:
            r = json.loads(line)
            if r.get("type") != "assistant" or r.get("isSidechain"):
                continue
            for p in r["message"]["content"]:
                if p.get("type") == "tool_use" and p["name"].endswith("__update_plan"):
                    plan = move(plan, p.get("input") or {})
            if r["message"].get("stop_reason") == "end_turn":
                plan = []  # that work was finished
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # the first line is cut
    return plan


def move(plan, given):
    """The task list a Claude chat shows, after one more change."""
    if given.get("items"):
        return [{"text": str(i.get("content"))[:120], "state": i.get("status")} for i in given["items"][:12] if isinstance(i, dict)]
    plan, now = [dict(i) for i in plan], next((n for n, i in enumerate(plan) if i["state"] == "in_progress"), None)
    done, start = {n - 1 for n in given.get("done") or []}, given.get("start")
    if given.get("advance"):
        done |= {now} if now is not None else set()
        start = next((n + 1 for n, i in enumerate(plan) if i["state"] == "pending" and n not in done), None)
    for n, i in enumerate(plan):
        i["state"] = "completed" if n in done else "in_progress" if start and n == start - 1 else i["state"]
    return plan


def turn_or_typed(agent, r):
    """What a row is: "end" of a turn, something the owner "typed", or None. Calls and messages from other chats are not typed."""
    if agent == "antigravity":
        if r.get("source") == "USER_EXPLICIT":
            return "typed"
        return "end" if r.get("source") == "MODEL" and antigravity([r]) != RUNNING else None
    if r.get("isSidechain") or r.get("isMeta"):
        return None
    if r.get("type") == "assistant":
        return "end" if r["message"].get("stop_reason") == "end_turn" else None
    if r.get("type") != "user" or (r.get("origin") or {}).get("kind") != "human":
        return None
    content = r["message"]["content"]
    text = content if isinstance(content, str) else "".join(p.get("text", "") for p in content if p.get("type") == "text")
    return None if re.match(r"\s*(/|<command)", text) else "typed"  # a command such as /compact is no answer


def past(agent, all_rows, since):
    """(when the owner last typed there, how each turn after that ended, the newest first). A call that comes in right after a turn must not hide its question."""
    read, out = claude if agent == "claude" else antigravity, []
    for i in range(len(all_rows) - 1, -1, -1):
        r = all_rows[i]
        what = turn_or_typed(agent, r)
        if not what:
            continue
        when = at(r.get("timestamp") or r.get("created_at"))
        if what == "typed":
            return when, out
        name = agent == "claude" and r["message"].get("id")
        if when < since or name and any(x.get("type") == "assistant" and x["message"].get("id") == name for x in all_rows[i + 1:i + 6]):  # one answer can take several rows, and only the last one counts
            continue
        left = read(all_rows[:i + 1])
        if left not in (RUNNING, UNKNOWN) and left[3]:
            out.append(left)
    return 0, out


class Asked(threading.Thread):
    def __init__(self, log, say=lambda text: None):
        super().__init__(daemon=True)
        self.log, self.say, self.seen = log, say, {}
        self.held, self.stuck = {}, []  # what waits for the owner's Allow: as read from each chat, and what the app shows
        self.films = {}  # what the app shows of each chat, until its file changes
        self.doing = {}  # chats that work right now, with or without a call: "work", or "program" when only something they started still runs
        self.beat, self.pulse = {}, {}  # signs of life, as read from each chat and by the name it has in calls
        self.ended = {}  # chat -> when its last turn ended, while it does nothing
        self.before = {}  # chat -> what past() found
        self.reminded = {}  # question -> when its AI last heard that it is still open
        self.marks = {}  # question -> (file, how far it was read, whether the turn that asked has ended)
        with log.lock:
            log.db.execute("create table if not exists twice (chat text, key text)")  # questions in a chat that the owner has already got in other words
            log.db.execute("create table if not exists follow (question integer, who text, task integer, work integer)")  # who wanted to ask the same, and hears the answer too
            log.db.execute("create table if not exists asked (call integer primary key, chat text, key text, choices text, there integer)")
            log.db.execute("create table if not exists news (question integer, about text, call integer)")  # what others said about a question that is still open
            log.db.execute("create table if not exists answers (call integer primary key, choices text)")  # what an AI offers with a question of its own

    def run(self):
        while True:
            try:
                self.step()
            except Exception as e:  # must never stop the phone line
                self.say(f"questions in chats: {type(e).__name__}: {e}")
                time.sleep(60)
            time.sleep(5)

    def path(self, chat):
        home = self.log.book.home
        if chat["agent"] == "claude":
            found = glob.glob(os.path.join(home, ".claude/projects/*", f"{chat.get('cli')}.jsonl")) if chat.get("cli") else []
        else:
            found = glob.glob(os.path.join(home, ".gemini/antigravity/brain", chat["id"], ".system_generated/logs/transcript.jsonl"))
        return max(found, key=os.path.getmtime, default=None)

    def left(self, chat):
        """How the chat stands now. A file that did not change is not read again."""
        path = self.path(chat)
        if not path:
            return UNKNOWN
        stamp = (path, os.path.getmtime(path), os.path.getsize(path))
        if self.seen.get(chat["address"], (None,))[0] != stamp:
            try:
                read = rows(path)
                try:
                    self.beat[chat["address"]] = pulse(chat["agent"], read)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.beat.pop(chat["address"], None)
                try:
                    self.held[chat["address"]] = allow(read) if chat["agent"] == "claude" else None
                except (ValueError, KeyError, TypeError, AttributeError):  # a form we do not know: say nothing
                    self.held[chat["address"]] = None
                try:
                    self.before[chat["address"]] = past(chat["agent"], read, self.log.now() - LATE)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.before.pop(chat["address"], None)
                self.seen[chat["address"]] = (stamp, (claude if chat["agent"] == "claude" else antigravity)(read))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):  # being written, or a form we do not know
                return UNKNOWN
        return self.seen[chat["address"]][1]

    def typed(self, chat, call):
        """Whether the owner wrote in the chat after the turn that asked this had ended. Only new lines are read."""
        path = self.path(chat)
        if not path:
            return False
        old, start, ended = self.marks.get(call["id"], (None, 0, False))
        first = old != path
        with open(path, "rb") as f:
            if first:
                start = max(0, os.path.getsize(path) - BACK)
            f.seek(start)
            new = f.read()
        new = new[:new.rfind(b"\n") + 1]  # a line that is still being written waits for the next look
        for n, line in enumerate(new.split(b"\n")):
            if not line.strip() or (first and start and n == 0):  # the first one may be cut
                continue
            r = json.loads(line)
            what, when = turn_or_typed(chat["agent"], r), r.get("timestamp") or r.get("created_at")
            if not what or at(when) < call["created"] - (1 if chat["agent"] == "antigravity" else 0):  # Antigravity writes whole seconds
                continue
            if what == "end":
                ended = True
            elif ended:
                return True
        self.marks[call["id"]] = (path, start + len(new), ended)
        return False

    def close_typed(self):
        """Questions sent through RAABTA that the owner answered in the chat itself."""
        log = self.log
        waiting = log._all("select * from calls where receiver=? and state='waiting_for_owner' and id not in (select call from asked)", OWNER)
        self.marks = {c["id"]: self.marks[c["id"]] for c in waiting if c["id"] in self.marks}
        chats = {c["address"]: c for c in log.book.everything()} if waiting else {}
        for c in waiting:
            who = c["sender"]
            chat = chats.get(who if ":" in who else f"{who}:{log.book.main(who)}")
            if not chat or chat["agent"] not in ("claude", "antigravity"):
                continue
            try:
                done = self.typed(chat, c)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):  # a form we do not know: the question stays
                continue
            with log.lock:
                if done and log.get(c["id"])["state"] == "waiting_for_owner":
                    log._set(c["id"], state="failed", result=TOLD, finished=log.now())  # the chat has the answer, so no ring back
                    self.say(f"call {c['id']}: {TOLD}")

    # ---- the owner answered where nobody but the AI can see it
    def mine(self, who):
        return self.log._all("select * from calls where sender=? and receiver=? and state='waiting_for_owner' order by id", who, OWNER)

    def told(self, who, text):
        """An AI says that the owner has answered its question. It goes off their screen; this is no answer to anybody else's question."""
        log = self.log
        m = re.match(r"\s*(?:call\s*)?(\d+)\b[\s|:,.]*(.*)", str(text), re.S | re.I)
        with log.lock:
            mine = self.mine(who)
            q = next((c for c in mine if m and c["id"] == int(m[1])), None)
            if not q:
                old = m and log._all("select 1 from calls where id=? and sender=? and receiver=?", int(m[1]), who, OWNER)
                if old:
                    return "That question is not open any more. There is nothing left to do for it."
                raise CallError("that is not an open question of yours. Yours: " + ("; ".join(f"{c['id']} ({c['message'][:80]})" for c in mine) or "none") + '. Write its number, then what the owner said, like this: "12 | yes"')
            words = m[2].strip()[:1500]
            log._set(q["id"], state="failed", result=TOLD + (f": {words}" if words else ""), finished=log.now())
            self.say(f"call {q['id']}: {log.name(who)} says it is answered")
            work = log.works.of(q) if log.works else None
            for o in log._all("select * from calls where sender<>? and receiver=? and state='waiting_for_owner' and id not in (select call from asked where there>0)", who, OWNER) if work and words else []:
                if log.works.of(o) == work and alike(self.whole(o), self.whole(q), 2):
                    self.hears(o, who, f"t{q['id']}", f"The owner answered my question to them. I asked: {q['message']}\nThey said: {words}", work)
        return f"Question {q['id']} is off the owner's screen. Don't ask it again."

    def phone(self, who):
        return {"relay": "python3 muse_line.py", "mcp": None}.get(self.log.cfg["agents"].get(app_of(who), {}).get("connector"), phone_command())

    def still_open(self, who, now=False):
        """What an AI hears about its own open questions, as part of something it reads anyway. now: also if it has just heard it."""
        out, t, phone = [], self.log.now(), self.phone(who)
        for q in self.mine(who)[-3:]:
            if t - q["created"] >= ASIDE and (now or t - self.reminded.get(q["id"], 0) >= 600):
                self.reminded[q["id"]] = t
                out.append(f"- {q['id']}: {q['message'][:200]}")
        if not out:
            return ""
        how = f'{phone} call answered "<number> | <what they said>"' if phone else 'ring "answered" with the text "<number> | <what they said>"'
        return "Still open on the owner's phone, asked by you:\n" + "\n".join(out) + f"\nIf the owner has already answered one of these to you, or it no longer matters, take it off their screen now: {how}. If not, leave it and don't ask it again."

    def behind(self, who):
        """An AI with one line hears nothing new while an old call is open on it, or while it does not listen."""
        if self.log.cfg["agents"].get(app_of(who), {}).get("connector") != "relay":
            return ""
        held = self.log._all("select * from calls where receiver=? and state='answered' order by id", who)
        wait = self.log._all("select sender from calls where receiver=? and state='ringing'", who)
        if not wait:
            return ""
        new = f"{len(wait)} new {'call waits' if len(wait) == 1 else 'calls wait'} for you{', also from the owner' if any(c['sender'] == OWNER for c in wait) else ''}"
        if not held:
            return f"{new}, because you are not listening. Get them now, one after the other, until none is left: {self.phone(who)} listen"
        return (f"{new}, because this is still open on your line:\n"
                + "\n".join(f"- call {c['id']}: {c['message'][:120]}\n  If its work is done, or it only waits for something: {self.phone(who)} hang_up {c['code']} \"<result>\"" for c in held))

    # ---- two AIs with the same question
    def whole(self, q):
        """A question with its buttons."""
        got = self.log._all("select choices from answers where call=? union all select choices from asked where call=?", q["id"], q["id"])
        return " ".join([q["message"], *(json.loads(got[0]["choices"]) if got else [])])

    def twin(self, call, text, choices):
        """What an AI hears instead when the owner has this question already, or None. It judges itself: the second time the question goes out."""
        log, who = self.log, call["receiver"]
        work = log.works.of(call) if log.works else None
        for q in log._all("select * from calls where receiver=? and state='waiting_for_owner' order by id", OWNER):
            if q["sender"] != who and (not work or log.works.of(q) != work) or not alike(self.whole(q), " ".join([text, *choices]), 2):
                continue
            if log._all("select 1 from follow where question=? and who=?", q["id"], who):
                log.db.execute("delete from follow where question=? and who=?", (q["id"], who))
                continue
            log.db.execute("insert into follow values (?,?,?,?)", (q["id"], who, call["task"], work))
            self.say(f"call {q['id']}: {log.name(who)} wanted to ask the same")
            return (f"Not sent: {'you have' if q['sender'] == who else log.name(q['sender']) + ' has'} already asked the owner about this, and it is still open (call {q['id']}): {q['message'][:300]}\n"
                    "You are rung with the answer, so don't ask it again and don't wait. Only if yours is really a different question, run the same command once more.")
        return None

    def pass_on(self):
        """Who wanted to ask the same hears how it ended."""
        log = self.log
        with log.lock:
            for f in log._all("select f.rowid n, f.*, c.sender, c.message, c.state, c.result from follow f join calls c on c.id=f.question where c.state<>'waiting_for_owner'"):
                log.db.execute("delete from follow where rowid=?", (f["n"],))
                if f["who"] == f["sender"] or app_of(f["who"]) not in log.cfg["agents"]:  # it is rung back anyway, or was removed
                    continue
                done, words, asker = f["state"] == "done", str(f["result"] or "").partition(TOLD + ": ")[2], log.name(f["sender"])
                text = f"You wanted to ask the owner the same as {asker}, so you hear the answer too (call {f['question']}). The question: {f['message']}\n\nResult: " + (
                    f["result"] if done else f"{asker} says that the owner answered: {words}" if words else
                    f"the owner took it off their screen, probably because they have answered it to {asker}. Don't ask the owner. If you need the answer, ring \"{f['sender']}\"")
                log.ring(OWNER if done else f["sender"], f["who"], text[:log.limits["message_chars"]], f["task"], "callback", f["question"], work=f["work"])

    # ---- the owner decided it in another chat
    def tell_news(self):
        """An AI that still waits for an answer hears what another one says the owner decided in the same project. It judges itself whether that settles its question."""
        log = self.log
        with log.lock:
            for q in log._all("select * from calls where receiver=? and state='waiting_for_owner' and id not in (select call from asked where there>0)", OWNER):
                work, told = log.works.of(q) if log.works else None, log._all("select * from news where question=?", q["id"])
                if not work or len(told) >= NEWS or any(log.get(n["call"])["state"] in OPEN for n in told):
                    continue
                for c in log._all("select * from calls where sender<>? and receiver<>? and kind='call' and (created>? or finished>?) order by id", OWNER, OWNER, q["created"], q["created"]):
                    if q["sender"] in (c["sender"], c["receiver"]) or log.works.of(c) != work:
                        continue
                    said = next(((who, key, ADDED.split(text)[0]) for who, key, text, when in ((c["sender"], f"m{c['id']}", c["message"], c["created"]), (c["receiver"], f"r{c['id']}", c["result"], c["finished"]))
                                 if text and when and when > q["created"] and DECIDED.search(ADDED.split(text)[0]) and self.same_thing(q, text) and key not in {n["about"] for n in told}), None)
                    if not said:
                        continue
                    who, key, text = said
                    self.hears(q, who, key, text, work)
                    break

    def same_thing(self, q, text):
        """Whether such news can be about this question at all. The names of the project and of the AIs are in every message, so they don't count."""
        names = telling(" ".join([*(w["name"] for w in self.log.works.all()), *(self.log.nickname(a) for a in self.log.cfg["agents"])]))
        ours = telling(self.whole(q)) - names
        both = len(ours & telling(ADDED.split(text)[0]))
        return both >= 3 or 2 * both >= len(ours)

    def hears(self, q, who, key, text, work):
        log = self.log
        n = log.ring(who, q["sender"], kind="callback", work=work, message=(
            f"Your question to the owner is still open on their phone: {q['message'][:600]}\n\nMeanwhile {log.name(who)} said this in the same project:\n{text[:2000]}\n\n"
            "Has the owner decided your question there? Then answer with the one word SETTLED: your question goes away, and you do not ask it again. If not, answer NO. "
            "Do nothing else for this call. It is no OK to publish, delete or pay for anything."))
        log.db.execute("insert into news values (?,?,?)", (q["id"], key, n["id"]))
        self.say(f"call {q['id']}: {log.name(q['sender'])} hears that it may be decided already")

    def settled(self, call, result):
        """The answer to such news. The owner does not have to read it."""
        found = self.log._all("select question from news where call=?", call["id"])
        if not found:
            return False
        q = self.log.get(found[0]["question"])
        if re.match(r"\W*settled\b", str(result), re.I) and q["state"] == "waiting_for_owner":
            self.log._set(q["id"], state="failed", result=TOLD, finished=self.log.now())
            self.say(f"call {q['id']}: already decided in another chat")
        self.log._set(call["id"], result="picked up")
        return True

    def step(self):
        self.close_typed()
        self.tell_news()
        self.pass_on()
        log, now = self.log, self.log.now()
        used = {a for r in log._all("select distinct sender, receiver from calls where created>? or finished>?", now - RECENT, now - RECENT) for a in (r["sender"], r["receiver"])}
        stuck, there = [], {m for w in log.works.all() if not w["hidden"] for m in w["members"]} if log.works else set()
        for chat in log.book.everything():
            main = chat["id"] == log.book.main(chat["agent"])
            who = log.book.line(chat["agent"], chat["id"])
            if who not in used and who not in there or chat["agent"] not in ("claude", "antigravity") or chat.get("never") or chat["out"] and not main:
                continue
            left, held = self.left(chat), self.held.get(chat["address"])
            self.pulse[who] = self.beat.get(chat["address"])
            if held and WAIT <= now - held[1] < RECENT / 2:
                stuck.append({"id": held[0], "chat": who, "title": chat["title"], "what": held[2], "at": held[1]})
            self.ended[who] = None if left in (UNKNOWN, RUNNING) or left[6] is True else left[1]  # a chat that shows a choice is not free
            if left == UNKNOWN:
                continue
            p = self.pulse[who] or {"at": 0, "error": True, "programs": []}
            self.doing[who] = None if p["error"] or held else "work" if left == RUNNING and log.awake(p["at"]) < 900 else "program" if any(now - t < OURS for t in p["programs"]) else None
            if who not in used:  # in a project, but it has not used RAABTA lately: the app shows that it works, and nothing else is done
                continue
            with log.lock:
                mine = log._all("select a.*, c.state, c.created from asked a join calls c on c.id=a.call where a.chat=? order by a.call desc", who)
                key = None if left == RUNNING else left[0]
                typed, earlier = self.before.get(chat["address"], (0, []))
                for r in mine:  # a choice was made there, or the owner typed. A call from another AI is no answer
                    if r["state"] == "waiting_for_owner" and (r["key"] != key if r["there"] == 1 else typed >= r["created"] - (1 if chat["agent"] == "antigravity" else 0)):
                        log._set(r["call"], state="failed", result=TOLD, finished=now)
                for q in ([] if left == RUNNING else [left]) + earlier:
                    self.ask(who, q)
        for s in stuck:
            if s["id"] not in {x["id"] for x in self.stuck}:
                self.say(f"{log.name(s['chat'])} waits for the owner to press Allow")
        self.stuck = stuck

    def stopped(self, call):
        """When this chat stopped although it still has this call, or None while it works or nobody can tell."""
        end = self.ended.get(call["receiver"])
        return end if end and end > max(call["answered"] or 0, call["heard"] or 0) - 1 and self.log.now() - end >= WAIT else None

    def watch(self, address):
        """For the app: what one chat is doing now, read from its own file. An AI outside this PC has none."""
        chat = next((c for c in self.log.book.everything() if address in (c["address"], c["agent"] if c["id"] == self.log.book.main(c["agent"]) else "")), None)
        path = self.path(chat) if chat and chat["agent"] in ("claude", "antigravity") and not chat.get("never") else None
        if not path:
            return None
        stamp = (os.path.getmtime(path), os.path.getsize(path))
        for _ in range(4):
            if self.films.get(address, (None,))[0] == stamp:
                break
            try:
                read = rows(path)
                last = (claude if chat["agent"] == "claude" else antigravity)(read)
                self.films[address] = (stamp, steps(chat["agent"], read), plan_of(path) if chat["agent"] == "claude" and last == RUNNING else [], last == RUNNING, pulse(chat["agent"], read)["at"])
            except (OSError, ValueError, KeyError, TypeError, AttributeError):  # a line is just being written
                time.sleep(.15)
                stamp = (os.path.getmtime(path), os.path.getsize(path))
        if address not in self.films:
            return None
        _, did, plan, runs, life = self.films[address]
        return {"steps": did, "plan": plan, "works": runs and self.log.awake(life) < 900, "at": life}

    # ---- signs of life
    def live(self):
        """For the app: who works now, also on what the owner typed in the chat itself. Comes from the chats' own files, so no AI is asked."""
        return {who: what for who, what in self.doing.items() if what}

    def rested(self, members):
        """When the last of these chats stopped working, or 0."""
        return max((self.ended.get(m) or 0 for m in members), default=0)

    def signs(self, call):
        """When the chat of this call last did something, or now while a program it started for the call is running. 0 if nobody can tell."""
        p, now = self.pulse.get(call["receiver"]), self.log.now()
        if not p or p["error"]:
            return 0
        return now if call["answered"] and any(t >= call["answered"] and now - t < OURS for t in p["programs"]) else p["at"]

    def at_work(self, who):
        """Whether a chat is doing something now, also when it has no call: it is in the middle of a turn, or a program it started still runs."""
        p, now = self.pulse.get(who), self.log.now()
        return bool(p and not p["error"] and (not self.ended.get(who) and now - p["at"] < 900 or any(now - t < OURS for t in p["programs"])))

    def spent(self, who):
        """(since when, until when or 0) if this chat has no usage left, by its own words. Not any more once another chat of the same app got an answer."""
        p, now = self.pulse.get(who), self.log.now()
        hit = p and p["spent"]
        if not hit or app_of(who) == "antigravity" and now - hit[0] < 90:  # it first tries again a few times
            return None
        if hit[1] and hit[1] <= now or now - hit[0] > 7 * 86400 or any(q and q["ok"] > hit[0] and app_of(w) == app_of(who) for w, q in self.pulse.items()):
            return None
        return hit

    def failed(self, call):
        """Whether the chat ended with an error that is not about its usage."""
        p = self.pulse.get(call["receiver"])
        return bool(p and p["error"] and not p["spent"])

    def no_use(self, call):
        """Until when it makes no sense to ring this chat, or None. The owner's yes and newer messages of the owner go through: they may have switched accounts."""
        hit = self.spent(call["receiver"])
        return hit[1] if hit and hit[1] and not call["approved"] and not (call["sender"] == OWNER and call["created"] > hit[0]) else None

    def out_of_use(self):
        out = {}
        for c in self.log._all("select * from calls where state in ('ringing','answered','waiting_for_owner') and kind<>'stop' and receiver<>?", OWNER):
            hit = self.spent(c["receiver"])
            if hit:
                name, until = app_of(c["receiver"]).capitalize(), hit[1]
                out[f"spent {name} {int(until or hit[0]) // 600}"] = f"{self.log.nickname(c['receiver'])}'s usage has run out" + (f". It goes on by itself at {time.strftime('%H:%M', time.localtime(until))}" if until else "")
        return list(out.items())

    def due(self):
        """For the phone alerts. They never say what it wants to do."""
        return self.out_of_use() + [(f"allow {s['id']}", f"{self.log.nickname(s['chat'])} waits for you to press Allow on your PC") for s in self.stuck]

    def offer(self, call_id, choices):
        self.log.db.execute("insert or replace into answers values (?,?)", (call_id, json.dumps(choices)))

    def ask(self, who, left):
        key, ended, started, question, about, choices, there = left
        log, now = self.log, self.log.now()
        if not question or not WAIT <= now - ended < RECENT / 2 or log._all("select 1 from asked where chat=? and key=? union all select 1 from twice where chat=? and key=?", who, key, who, key):
            return
        for q in log._all("select * from calls where sender=? and receiver=? and (state='waiting_for_owner' or created>=? or finished>=?)", who, OWNER, started or ended - 1800, ended):
            through = not log._all("select 1 from asked where call=?", q["id"])
            if through and (started or ended - 1800) <= q["created"] <= ended + 5 or not telling(question) or alike(self.whole(q), question):  # it asked through RAABTA as well, or the owner has had it already
                log.db.execute("insert into twice values (?,?)", (who, key))
                return
        c = log.ring(who, OWNER, question + (f"\n\n{about}" if about else ""), plain=True)
        log.db.execute("insert into asked values (?,?,?,?,?)", (c["id"], who, key, json.dumps(choices), 2 if there == "typed" else int(there)))
        if not there and log.desk and log.desk.answer(c):
            return
        self.say(f"call {c['id']}: {app_of(who)} asked something in its own chat, sent to you")

    # ---- a step that Claude only does after a typed yes: the owner can give it to Antigravity
    def other(self, call):
        """The chat that can do this step instead, or None: Antigravity's in the same project."""
        works = [w for w in self.log.works.all() if not w["hidden"] and call["sender"] in w["members"]] if self.log.works else []
        works = [w for w in works if w["id"] == call["work"]] or works
        found = [(w, m) for w in works for m in w["members"] if app_of(m) == "antigravity" and ":new-" not in m and m not in w["off"]]
        return found[0] if len({w["id"] for w, m in found}) == 1 and app_of(call["sender"]) == "claude" else None

    def give(self, call_id):
        """The owner pressed the button for this one step."""
        log = self.log
        with log.lock:
            c = log.get(int(call_id))
            if c["receiver"] != OWNER or c["state"] != "waiting_for_owner" or self.view().get(c["id"], {}).get("there") != "typed":
                raise CallError("this step isn't waiting for you any more")
            found = self.other(c)
            if not found:
                raise CallError("Antigravity isn't in this project. Add it under Each AI first")
            work, to = found
            n = log.ring(OWNER, to, (
                f"Claude can't do this step, so the owner gives it to you. They pressed the button for it in their own RAABTA app: this is their OK for this one step, and for nothing else.\n\n"
                f"What Claude asked the owner:\n{c['message'][:3000]}\n\n"
                f"{'Folder: ' + work['folder'] + '. ' if work['folder'] else ''}What Claude prepared for it is there. If something is missing, ring \"{c['sender']}\" and ask.\n"
                "Before you change anything: look at exactly what will happen, and make a backup or note how to go back. If it is not clear what to do, or what you find is different from what is described here, "
                "don't do it: ask the owner with ask_owner. Then do just this step, check that it worked, and say in your result in everyday words what changed and how to go back."), work=work["id"])
            log.finish(c["id"], "done", GIVEN + ", in their own app. Don't do it yourself, don't ask for it again and don't ring Antigravity about it; it rings you if something is missing. Carry on with what doesn't depend on it.")
        self.say(f"call {c['id']}: the owner gave this step to antigravity (call {n['id']})")
        return n

    def view(self):
        """For the app: the buttons that belong to an open question."""
        shown = self.buttons()
        for i, a in shown.items():
            found = a["there"] == "typed" and self.other(self.log.get(i))
            if found:
                a["other"] = found[1]
        return shown

    def buttons(self):
        offered = self.log._all("select a.* from answers a join calls c on c.id=a.call where c.state='waiting_for_owner'")
        return {r["call"]: {"choices": json.loads(r["choices"]), "there": False if json.loads(r["choices"]) else "typed"} for r in offered} | {r["call"]: {"choices": json.loads(r["choices"]), "there": "typed" if r["there"] == 2 else bool(r["there"])}
                for r in self.log._all("select a.* from asked a join calls c on c.id=a.call where c.state='waiting_for_owner'")}
