"""The task board: hands each approved task to its chat as soon as that chat is free. No AI, so waiting costs nothing.

A project goes: planning -> draft -> asking (the owner's OK) -> running -> checking (the lead) -> done. Or paused, or stopped.
A task goes:    waiting -> working -> done. Or stuck (with the lead or the owner), skipped, or cancelled.
"""
import json
import threading
import time

from core import OWNER, CallError, phone_command

SCHEMA = """
create table if not exists projects (id integer primary key, name text, folder text, goal text, lead text, members text, state text,
  list integer default 1, lead_call integer, note text, created real);
create table if not exists tasks (id integer primary key, project integer, n integer, list integer, title text, details text, who text,
  after text, files text, state text default 'waiting', fails integer default 0, asked integer default 0, call integer, result text, started real, finished real,
  unique (project, n));
create table if not exists task_starts (project integer, at real);
"""
OVER = ("done", "skipped")
ENDED = ("done", "failed", "missed")


def clean(path, folder):
    path = path.replace("\\", "/").strip().rstrip("/")
    if folder and not (":" in path or path.startswith("/")):
        path = f"{folder}/{path}"
    parts = []
    for p in path.lower().split("/"):
        parts.pop() if p == ".." and parts else parts.append(p) if p not in ("", ".", "..") else None
    return parts


class Board:
    def __init__(self, log, say=lambda text: None):
        self.log, self.say, self.problem = log, say, None
        with log.lock:
            log.db.executescript(SCHEMA)

    # ---- reading
    def project(self, pid):
        rows = self.log._all("select * from projects where id=?", pid)
        if not rows:
            raise CallError(f"there is no project {pid}")
        return {**rows[0], "members": json.loads(rows[0]["members"])}

    def tasks(self, pid, **match):
        rows = self.log._all("select * from tasks where project=? order by n", pid)
        return [t for t in ({**r, "after": json.loads(r["after"]), "files": json.loads(r["files"])} for r in rows) if all(t[k] == v for k, v in match.items())]

    def task(self, pid, n):
        rows = self.tasks(pid, n=int(n))
        if not rows:
            raise CallError(f"project {pid} has no task {n}")
        return rows[0]

    def _set(self, table, row, **values):
        self.log.db.execute(f"update {table} set {', '.join(k + '=?' for k in values)} where id=?", (*values.values(), row["id"]))

    def late(self, call_id):
        """True if a call was given out a while ago and the chat has not started, for example because its usage ran out."""
        if not call_id or self.log.paused():
            return False
        c = self.log.get(call_id)
        return c["state"] in ("ringing", "answered") and not c["heard"] and self.log.now() - c["created"] > self.log.limits.get("late_minutes", 15) * 60

    def view(self, longest=600):
        """What the app shows."""
        cut = lambda v: v[:longest] + " ..." if v and len(v) > longest else v
        out = []
        for p in self.log._all("select id from projects where state<>'stopped' order by state='done', id desc limit 12"):
            p = self.project(p["id"])
            out.append({**{k: p[k] for k in ("id", "name", "folder", "lead", "members", "state")}, "goal": cut(p["goal"]), "note": cut(p["note"]), "lead_late": self.late(p["lead_call"]), "tasks": [
                {"late": t["state"] == "working" and self.late(t["call"]), **{k: t[k] for k in ("n", "title", "who", "after", "state", "asked")}, "details": cut(t["details"]), "result": cut(t["result"])}
                for t in self.tasks(p["id"], list=p["list"])]})
        return out

    def due(self):
        """(key, text) for each moment the owner should hear about. Never names a project or a task."""
        out = []
        for p in self.log._all("select * from projects"):
            if p["state"] == "asking":
                out.append((f"list {p['id']} {p['list']}", "A task list is ready for your OK"))
            if p["state"] == "done":
                out.append((f"project {p['id']} {p['list']}", "A project's task list is finished"))
            if p["state"] != "stopped" and self.late(p["lead_call"]):
                out.append((f"late {p['lead_call']}", "A project's lead has not started"))
            for t in self.tasks(p["id"], state="working"):
                if self.late(t["call"]):
                    out.append((f"late {t['call']}", "A project task has not been picked up"))
            for t in self.tasks(p["id"], state="stuck"):
                if t["asked"] == 2:
                    out.append((f"stuck {t['id']} {t['fails']}", "A project task is stuck and needs you"))
        return out

    # ---- what the owner does
    def owner(self, action, b):
        with self.log.lock:
            if action == "project_new":
                return {"id": self.create(b["name"], b.get("folder", ""), b["goal"], b["lead"], b["members"])}
            p = self.project(b["id"])
            if action == "project_ok" and p["state"] == "asking":
                self._set("projects", p, state="running", note=None)
            elif action == "project_change" and p["state"] in ("asking", "draft"):
                self._set("projects", p, state="planning", note=None)
                self.ring_lead(p, f"The owner looked at the task list for project {p['id']} ({p['name']}) and wants changes:\n{b['text']}\n\n"
                               f"Current list:\n{self.written(p)}\n\n{self.how(p)}")
            elif action == "project_pause" and p["state"] == "running":
                self._set("projects", p, state="paused")
            elif action == "project_resume" and p["state"] == "paused":
                self._set("projects", p, state="running")
            elif action == "project_stop" and p["state"] != "stopped":
                self._set("projects", p, state="stopped")
                for t in self.tasks(p["id"]):
                    if t["state"] == "working" and self.log.get(t["call"])["state"] == "ringing":
                        self.log.cancel(t["call"])
                    if t["state"] in ("waiting", "working", "stuck"):
                        self._set("tasks", t, state="cancelled")
            elif action == "project_lead" and p["state"] != "stopped":
                self.new_lead(p, self.member(p, b["to"]))
            elif action == "task_move":
                t, to = self.task(p["id"], b["n"]), self.member(p, b["to"])
                if t["state"] not in ("waiting", "working", "stuck"):
                    raise CallError(f"task {t['n']} is already {t['state']}")
                if to == t["who"]:
                    raise CallError("that chat already has this task")
                if t["state"] == "working":
                    self.take_back(t["call"])
                self._set("tasks", t, who=to, state="waiting", fails=0, asked=0, call=None)
            elif action in ("task_retry", "task_skip"):
                t = self.task(p["id"], b["n"])
                if t["state"] != "stuck":
                    raise CallError(f"task {t['n']} is not stuck")
                self._set("tasks", t, state="waiting" if action == "task_retry" else "skipped", asked=0, fails=0)
            else:
                raise CallError(f"that can't be done while the project is {p['state']}")
            return {"ok": True}

    def member(self, p, who):
        """The address of whoever takes over. A chat from outside the project joins it."""
        who = self.log.book.find(who)
        if who == OWNER:
            raise CallError("the owner cannot be a member")
        if who not in p["members"]:
            p["members"].append(who)
            self._set("projects", p, members=json.dumps(p["members"]))
        return who

    def take_back(self, call_id):
        """End a call that goes to someone else. If the first chat turns up later, it is told to stop."""
        if self.log.get(call_id)["state"] not in ENDED:
            self.log.finish(call_id, "failed", "given to another chat by the owner")

    def new_lead(self, p, who):
        if who == p["lead"]:
            raise CallError("that chat already leads this project")
        old, call = p["lead"], p["lead_call"]
        p["lead"] = who
        self._set("projects", p, lead=who)
        if call and self.log.get(call)["state"] not in ENDED:  # it was asked for something: ask the new lead the same
            text = self.log.get(call)["message"].replace(self.phone(old) + " ", "PHONE ")
            self.take_back(call)
            self.ring_lead(p, text)

    def create(self, name, folder, goal, lead, members, until=""):
        name, goal = str(name).strip()[:80], str(goal).strip()
        if not name or not goal or len(goal) > 6000:
            raise CallError("a project needs a name and a goal")
        goal += f"\n\n{until}" * bool(until)
        lead = self.log.book.find(lead)
        members = list(dict.fromkeys([lead, *(self.log.book.find(m) for m in members)]))
        if OWNER in members:
            raise CallError("the owner cannot be a member")
        cur = self.log.db.execute("insert into projects (name, folder, goal, lead, members, state, created) values (?,?,?,?,?,'planning',?)",
                                  (name, str(folder).replace("\\", "/").strip().rstrip("/"), goal, lead, json.dumps(members), self.log.now()))
        p = self.project(cur.lastrowid)
        who = "\n".join(f"- {self.log.name(m)}   [{m}]" for m in members)
        self.ring_lead(p, f"You lead project {p['id']} ({name}).{' Folder: ' + p['folder'] if p['folder'] else ''}\n\nWhat the owner wants:\n{goal}\n\nMembers:\n{who}\n\n{self.how(p)}")
        return p["id"]

    # ---- what the lead does
    def how(self, p):
        return (f"Write the task list, then send it for the owner's OK. Do not start the work itself in this call.\n"
                f"  PHONE add_task {p['id']} \"title\" \"member address\" \"full instructions\" --after 1,2 --files a.py,docs/\n"
                f"  PHONE tasks {p['id']}          PHONE remove_task {p['id']} 3          PHONE submit {p['id']}\n"
                "Write each task so that it can be done without this chat: members cannot see it. --after names tasks that must finish first. "
                "--files names what the task changes; tasks that share a file never run together, and one without --files runs alone. "
                "After the OK, tasks are handed out by themselves, so do not ring the members about them.")

    def lead(self, who, action, b):
        with self.log.lock:
            p = self.project(b["project"])
            if who not in p["members"]:
                raise CallError("this chat is not a member of that project")
            if action == "tasks":
                return {"say": f"Project {p['id']}: {p['name']} ({p['state']})\n{self.written(p)}"}
            if who != p["lead"]:
                raise CallError("only the lead can change the task list")
            if action == "retry":
                t = self.task(p["id"], b["n"])
                if t["state"] != "stuck" or t["asked"] != 1:
                    raise CallError(f"task {t['n']} is not waiting for the lead")
                self._set("tasks", t, state="waiting", details=f"{t['details']}\n\nFrom the lead, after it failed: {str(b['text'])[:3000]}")
                return {"say": f"Task {t['n']} will be tried again."}
            if p["state"] in ("checking", "done") and action == "add_task":  # a follow-up list, which needs a new OK
                p["list"] += 1
                self._set("projects", p, state="planning", list=p["list"])
            elif p["state"] not in ("planning", "draft"):
                raise CallError(f"the list can't change while the project is {p['state']}")
            mine = self.tasks(p["id"], list=p["list"])
            if action == "add_task":
                return {"say": self.add(p, b)}
            if action == "remove_task":
                t = self.task(p["id"], b["n"])
                if t["list"] != p["list"] or any(t["n"] in x["after"] for x in mine):
                    raise CallError("that task is in an earlier list, or another task comes after it")
                self.log.db.execute("delete from tasks where id=?", (t["id"],))
                return {"say": f"Task {t['n']} is removed."}
            if action == "submit":
                if not mine:
                    raise CallError("the list is empty")
                self._set("projects", p, state="asking", note=None)
                return {"say": "The owner has been asked for an OK. Nothing more to do now: finish your call."}
            raise CallError("unknown request")

    def add(self, p, b):
        title, details, who = str(b["title"]).strip()[:120], str(b["details"]).strip(), self.log.book.find(b["who"])
        everything = self.tasks(p["id"])
        after = sorted({int(n) for n in b.get("after") or []})
        if not title or not details or len(details) > 6000:
            raise CallError("a task needs a title and instructions of up to 6000 characters")
        if who not in p["members"]:
            raise CallError(f"{self.log.name(who)} is not a member; members: {', '.join(p['members'])}")
        if set(after) - {t["n"] for t in everything}:
            raise CallError("--after can only name tasks that are already on the list")
        if len(everything) >= 60:
            raise CallError("a project can have up to 60 tasks")
        n = max([t["n"] for t in everything], default=0) + 1
        files = [str(f).strip()[:300] for f in b.get("files") or [] if str(f).strip()]
        self.log.db.execute("insert into tasks (project, n, list, title, details, who, after, files) values (?,?,?,?,?,?,?,?)",
                            (p["id"], n, p["list"], title, details, who, json.dumps(after), json.dumps(files)))
        return f"Task {n} is added."

    def written(self, p):
        return "\n".join(f"{t['n']}. [{t['state']}] {t['title']}: {self.log.name(t['who'])}" + (f", after {', '.join(map(str, t['after']))}" if t["after"] else "") +
                         (f"\n   Result: {t['result'][:700]}" if t["result"] else "") for t in self.tasks(p["id"], list=p["list"])) or "The list is empty."

    def ring_lead(self, p, text):
        call = self.log.ring(OWNER, p["lead"], text.replace("PHONE ", self.phone(p["lead"]) + " ")[:self.log.limits["message_chars"]], kind="task")
        self._set("projects", p, lead_call=call["id"])

    def phone(self, address):
        how = self.log.cfg["agents"].get(address, {}).get("connector")
        return {"relay": "python3 muse_line.py", "mcp": "project_command"}.get(how) or phone_command()

    # ---- running, once a second
    def step(self):
        with self.log.lock:
            self.log.expire()
            for row in self.log._all("select id from projects where state not in ('stopped')"):
                p = self.project(row["id"])
                self.collect(p)
                self.lead_finished(self.project(p["id"]))
                p = self.project(p["id"])
                if p["state"] == "running" and not self.log.paused():
                    self.hand_out(p)

    def collect(self, p):
        """Take in results. A failure is tried once more, then goes to the lead, then to the owner."""
        for t in self.tasks(p["id"], state="working"):
            call = self.log.get(t["call"])
            if call["state"] not in ENDED:
                continue
            if call["state"] == "done":
                self._set("tasks", t, state="done", result=call["result"], finished=self.log.now())
                self.say(f"project {p['id']}: task {t['n']} is done")
                continue
            fails = t["fails"] + 1
            self._set("tasks", t, state="waiting" if fails == 1 else "stuck", fails=fails, asked=0, result=f"Failed: {call['result']}")
            self.say(f"project {p['id']}: task {t['n']} failed ({fails})")
        for t in self.tasks(p["id"], state="stuck", asked=0):
            free = not p["lead_call"] or self.log.get(p["lead_call"])["state"] in ENDED
            if t["fails"] >= 3:
                self._set("tasks", t, asked=2)
            elif free:  # one question to the lead at a time
                self._set("tasks", t, asked=1)
                self.ring_lead(p, f"Task {t['n']} of project {p['id']} ({p['name']}) failed twice.\nTask: {t['title']}\n{t['details']}\n\n{t['result']}\n\n"
                               f"If you can see what to do differently, run: PHONE retry {p['id']} {t['n']} \"what to do differently\"\n"
                               "If not, just finish this call and say why: the owner is asked instead.")
                p = self.project(p["id"])

    def lead_finished(self, p):
        """When the lead's call ends, move on with whatever it did."""
        if not p["lead_call"]:
            return
        call = self.log.get(p["lead_call"])
        if call["state"] not in ENDED:
            return
        self._set("projects", p, lead_call=None)
        if p["state"] == "planning":
            self._set("projects", p, state="draft", note=f"The lead stopped without sending a list: {call['result']}")
        elif p["state"] == "checking":
            self._set("projects", p, state="done", note=call["result"] if call["state"] == "done" else "The tasks are done, but the lead did not check them.")
        for t in self.tasks(p["id"], state="stuck", asked=1):
            self._set("tasks", t, asked=2)

    def hand_out(self, p):
        tasks = self.tasks(p["id"], list=p["list"])
        if tasks and all(t["state"] in OVER for t in tasks):
            if p["lead_call"]:
                return
            self._set("projects", p, state="checking")
            return self.ring_lead(p, f"Every task of project {p['id']} ({p['name']}) is finished.\n\nWhat the owner wanted:\n{p['goal']}\n\n{self.written(p)}\n\n"
                                  "Check the work against the goal. Finish this call with a short summary for the owner. If something is missing, first add tasks and submit "
                                  f"them as a new list:\n  PHONE add_task {p['id']} \"title\" \"member address\" \"instructions\" --files a.py\n  PHONE submit {p['id']}")
        over = {t["n"] for t in self.tasks(p["id"]) if t["state"] in OVER}
        for t in tasks:
            if t["state"] != "waiting" or set(t["after"]) - over or not self.may_start(p, t):
                continue
            started = self.log._all("select count(*) n from task_starts where project=? and at>?", p["id"], self.log.now() - 3600)[0]["n"]
            if 0 < self.log.limits.get("tasks_per_hour", 0) <= started:
                return
            before = "\n".join(f"Task {b['n']} ({b['title']}): {b['result'][:1500]}" for b in tasks if b["n"] in t["after"] and b["result"])
            text = (f"Task {t['n']} of project {p['id']} ({p['name']}).{' Folder: ' + p['folder'] if p['folder'] else ''}\n{t['title']}\n\n{t['details']}"
                    + (f"\n\nOnly change: {', '.join(t['files'])}" if t["files"] else "") + (f"\n\nResults this builds on:\n{before}" if before else "")
                    + (f"\n\nIt was tried before. {t['result'][:1500]}" if t["result"] else ""))
            self.log.db.execute("begin")  # the call and the note of it belong together, even if the PC goes off right here
            try:
                call = self.log.ring(p["lead"] if p["lead"] != t["who"] else OWNER, t["who"], text[:self.log.limits["message_chars"]], kind="task")
                self._set("tasks", t, state="working", call=call["id"], started=self.log.now())
                self.log.db.execute("insert into task_starts values (?,?)", (p["id"], self.log.now()))
                self.log.db.execute("commit")
            except BaseException:
                self.log.db.execute("rollback")
                raise
            self.say(f"project {p['id']}: task {t['n']} goes to {self.log.name(t['who'])}")

    def may_start(self, p, t):
        if self.log._all("select 1 from calls where receiver=? and state in ('ringing','answered') limit 1", t["who"]):
            return False  # that chat is busy
        mine = self.places(p, t)
        for row in self.log._all("select project, n from tasks where state='working'"):
            other = self.project(row["project"])
            for a in mine:
                for b in self.places(other, self.task(other["id"], row["n"])):
                    if a[:len(b)] == b or b[:len(a)] == a:  # the same file, or one inside the other
                        return False
        return True

    def places(self, p, t):
        """What a task changes. One that names no files is taken to change the whole project."""
        home = clean(p["folder"], "") or [f"project {p['id']}"]
        return [clean(f, p["folder"]) if p["folder"] or ":" in f else home + clean(f, "") for f in t["files"]] or [home]

    def run(self):
        while True:
            time.sleep(1)
            try:
                self.step()
                if self.log.works:
                    self.log.works.step()
                self.problem = None
            except Exception as e:  # the phone line must go on; say each new problem once
                text = f"board: {type(e).__name__}: {e}"
                if text != self.problem:
                    self.say(text)
                self.problem = text

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
