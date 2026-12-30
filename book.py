"""The phone book: every chat that can be rung. It reads the lists the two apps keep on this PC and never changes them. No AI.

An address is an agent's name for its main line ("claude"), or the name and a chat's own id ("claude:local_8b5a...").
"""
import calendar
import glob
import json
import os
import re
import sqlite3
import threading
import time
from urllib.parse import unquote

from core import OWNER, CallError, app_of


def folder(uri):
    return re.sub(r"^file:///", "", unquote(uri)).replace("\\", "/").rstrip("/")


class Book:
    KEEP = 10  # seconds before the lists are read again

    def __init__(self, cfg, main=lambda agent: None, home=None):
        self.agents, self.main = cfg["agents"], main  # main(agent) is the chat id behind that agent's main line
        self.reachable = lambda agent: cfg["agents"].get(agent, {}).get("connector") != "relay"  # an agent outside this PC counts once it is paired
        self.left_out = [w.lower() for w in cfg.get("left_out", [])]
        self.never = [w.lower() for w in cfg.get("never", [])]  # the switchboard's own helpers: not even offered
        self.let_in, self.kept_out = set(cfg.get("let_in", [])), set()  # single chats, by address, that the owner chose; this goes before left_out. Side chats stay out
        self.operator = lambda: cfg.get("operator")  # the chat that passes calls on is a helper too, whatever it is called
        self.home = home or os.environ.get("SWITCHBOARD_HOME") or os.path.expanduser("~")
        self.lock, self.read_at, self.all, self.problem = threading.Lock(), 0, [], {}

    # ---- reading the apps' own lists
    def claude(self):
        found = {}
        for path in glob.glob(os.path.join(self.home, "AppData/Local/Claude-Data/*/claude-code-sessions/*/*/local_*.json")):
            found.setdefault(path.replace("\\", "/").split("/claude-code-sessions/")[0], []).append(path)
        if not found:
            return []
        newest = max(found.values(), key=lambda paths: max(map(os.path.getmtime, paths)))  # older copies of the app's data stay behind after updates
        chats = []
        for path in newest:
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):  # being written right now: it is back on the next read
                continue
            if not d.get("isArchived"):
                where = folder(d.get("cwd") or "")
                chats.append({"id": d["sessionId"], "cli": d.get("cliSessionId"), "title": d.get("title") or "Untitled chat", "project": where.split("/")[-1] or where,
                              "folders": where, "where": [where], "at": (d.get("lastActivityAt") or 0) / 1000, "parent": d.get("forkedFromSessionId")})
        return chats

    def antigravity(self):
        base = os.path.join(self.home, ".gemini")
        path = os.path.join(base, "antigravity/conversation_summaries.db")
        if not os.path.exists(path):
            return []
        projects = {}
        for p in glob.glob(os.path.join(base, "config/projects/*.json")):
            with open(p, encoding="utf-8-sig") as f:
                d = json.load(f)
            projects[d["id"]] = d.get("name") or ""
        db = sqlite3.connect("file:" + path.replace("\\", "/").replace("#", "%23").replace("?", "%3f") + "?mode=ro", uri=True, timeout=3)
        try:  # chats that agents started for themselves have a parent or an agent name, and are not listed
            rows = db.execute("select conversation_id, title, preview, project_id, workspace_uris, last_modified_time from conversation_summaries "
                              "where parent_conversation_id='' and agent_name='' and killed=0").fetchall()
        finally:
            db.close()
        chats = []
        for cid, title, preview, project, uris, at in rows:
            where = [folder(u) for u in json.loads(uris or "[]")]
            chats.append({"id": cid, "title": title or " ".join(preview.split())[:60] or "Untitled chat",
                          "project": projects.get(project) or (where[0].split("/")[-1] if where else "Outside of Project"),
                          "folders": " ".join(where), "where": where, "at": calendar.timegm(time.strptime(at[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")), "parent": None})
        return chats

    def everything(self):
        with self.lock:
            if time.time() - self.read_at > self.KEEP:
                chats = []
                for agent in self.agents:
                    try:
                        mine = getattr(self, agent)() if agent in ("claude", "antigravity") else []
                        self.problem.pop(agent, None)
                    except (OSError, ValueError, KeyError, sqlite3.Error) as e:  # keep the last good list
                        self.problem[agent] = f"{type(e).__name__}: {e}"
                        mine = [c for c in self.all if c["agent"] == agent]
                    fits = lambda c, words: any(w in f"{c['title']}\n{c['project']}\n{c['folders']}".lower() for w in words)
                    never = {c["id"] for c in mine if fits(c, self.never) or agent == "claude" and c["id"] == self.operator()}
                    out = never | {c["id"] for c in mine if fits(c, self.left_out) or f"{agent}:{c['id']}" in self.kept_out}
                    for c in mine:
                        address, helper = f"{agent}:{c['id']}", c["id"] in never or c["parent"] in never
                        chats.append({**c, "agent": agent, "address": address, "never": helper, "out": helper or (c["id"] in out or c["parent"] in out) and address not in self.let_in})
                self.all, self.read_at = sorted(chats, key=lambda c: -c["at"]), time.time()
            return self.all

    # ---- using it
    def own(self, agent):
        """The address of the chat behind an app's name, if the settings name one: it is a chat like any other, so it can be in a project."""
        chat = self.agents.get(agent, {}).get("main")
        return next((c["address"] for c in self.everything() if chat and c["agent"] == agent and c["id"] == chat and not c["out"]), None)

    def line(self, agent, chat):
        """What a chat is called in calls."""
        return self.own(agent) or agent if chat == self.main(agent) else f"{agent}:{chat}"

    def chats(self):
        """Chats that can be rung, newest first. A main line that is no chat of its own is not repeated here."""
        return [c for c in self.everything() if not c["out"] and (c["id"] != self.main(c["agent"]) or c["address"] == self.own(c["agent"]))]

    def blocked(self):
        """Chats the owner kept out, newest first. Only the owner sees them, and can let them in."""
        return [c for c in self.everything() if c["out"] and not c.get("never") and c["id"] != self.main(c["agent"])]

    def name(self, address):
        if ":" not in address:
            return address
        agent = app_of(address)
        if ":new-" in address:
            return f"a new {agent} chat"
        return next((f"{c['title']} ({agent})" for c in self.everything() if c["address"] == address), f"a chat in {agent}")

    def find(self, text):
        """The address for an agent, an address, a chat's name, or "agent/chat name"."""
        text = str(text).strip()
        if text == OWNER or text.lower() in self.agents:
            if text != OWNER and not self.reachable(text.lower()):
                raise CallError(f"{text.capitalize()} is not connected yet")
            return self.own(text.lower()) or text.lower()
        agent, slash, rest = text.partition("/")
        if slash and rest.strip().lower() == "main" and agent.strip().lower() in self.agents:
            return self.find(agent)
        chats, want = self.chats(), text.lower()
        for c in chats:
            if text == c["address"]:
                return text
        if slash and agent.strip().lower() in self.agents:
            chats, want = [c for c in chats if c["agent"] == agent.strip().lower()], rest.strip().lower()
        exact = [c for c in chats if c["title"].lower() == want]
        near = exact or [c for c in chats if want and want in f"{c['project']} {c['title']}".lower()]
        if len(near) == 1:
            return near[0]["address"]
        if near:
            raise CallError(f"{text!r} fits {len(near)} chats; use one of these addresses: " +
                            "; ".join(f"{c['address']} = {c['title']} ({c['agent']}, {c['project']})" for c in near[:8]))
        raise CallError(f"no chat or agent called {text!r} is in the phone book")

    def caller(self, agent, chat):
        """The address of a chat that starts a call itself."""
        if chat and chat == self.main(agent):
            return self.line(agent, chat)
        address = f"{agent}:{chat}"
        if not any(c["address"] == address for c in self.chats()):
            raise CallError("this chat is not in the phone book, so it cannot make calls")
        return address
