"""Writes the switchboard's entry into an AI app's own MCP settings, and takes it out again. It changes nothing else: if a file
can't be read, or anything besides our entry would change, it stops. Formats from the apps' own documentation. No AI."""
import json
import os
import re
import sys
import time
import tomllib

from core import HERE, CallError

PROGRAM = HERE.replace("\\", "/") + "/connectors/switchboard_mcp.py"
PYTHON = re.sub(r"pythonw\.exe$", "python.exe", sys.executable, flags=re.I).replace("\\", "/")
KNOWN = {"cursor": (".cursor", "mcp.json"), "codex": (".codex", "config.toml")}  # folder in the home folder, settings file


class Settings:
    def __init__(self, home, backups):
        self.home, self.backups = home, backups

    def found(self, name):
        """True if the app is on this PC. It makes its folder the first time it is opened."""
        return os.path.isdir(os.path.join(self.home, KNOWN[name][0]))

    def path(self, name):
        return os.path.realpath(os.path.join(self.home, *KNOWN[name]))

    # ---- reading: the text, what it means, and our part of it
    def read(self, name):
        path = self.path(name)
        try:
            with open(path, "rb") as f:
                text = f.read().decode("utf-8")
        except FileNotFoundError:
            return None, "", {}
        except (OSError, ValueError):
            raise CallError(self.stop(name))
        return text, text, self.parse(name, text)

    def parse(self, name, text):
        try:
            data = (tomllib.loads(text) if name == "codex" else json.loads(text.lstrip("\ufeff"))) if text.strip("\ufeff \r\n\t") else {}
        except ValueError:
            raise CallError(self.stop(name))
        if not isinstance(data, dict) or not isinstance(self.servers(name, data), dict):
            raise CallError(self.stop(name))
        return data

    def stop(self, name):
        return f"{name.capitalize()}'s settings file can't be read safely, so nothing was changed. Use the setup message on your PC instead"

    def servers(self, name, data):
        return data.get("mcp_servers" if name == "codex" else "mcpServers", {})

    def without(self, name, data):
        """Everything in the file except our entry, to check that nothing else changes."""
        key = "mcp_servers" if name == "codex" else "mcpServers"
        rest = {k: v for k, v in data.items() if k != key}
        others = {k: v for k, v in self.servers(name, data).items() if k != "switchboard"}
        return rest, others

    def ours(self, entry):
        return isinstance(entry, dict) and any(str(a).replace("\\", "/").endswith("/connectors/switchboard_mcp.py") for a in entry.get("args") or [])

    # ---- changing
    def block(self, name, end="\n"):
        return end.join([f"[mcp_servers.switchboard]", f"command = {json.dumps(PYTHON)}", f"args = {json.dumps([PROGRAM, '--app', name])}", ""])

    def add(self, name):
        before, text, data = self.read(name)
        entry = {"command": PYTHON, "args": [PROGRAM, "--app", name]}
        old = self.servers(name, data).get("switchboard")
        if old is not None and not self.ours(old):
            raise CallError(f"{name.capitalize()} already has another server called switchboard, so nothing was changed")
        if old is not None and old.get("command") == PYTHON and old.get("args") == entry["args"]:
            return
        if name == "codex":
            if old is not None:
                text = self.cut(name, text)
            end = "\r\n" if "\r\n" in text else "\n"
            text = text + (end if text and not text.endswith("\n") else "") + (end if text.strip() else "") + self.block(name, end)
        else:
            text = json.dumps({**data, "mcpServers": {**self.servers(name, data), "switchboard": {"type": "stdio", **entry}}}, indent=2, ensure_ascii=False) + "\n"
        self.write(name, before, text, data, True)

    def remove(self, name):
        """Takes our entry out. False if there is something of ours that has to be taken out by hand."""
        before, text, data = self.read(name)
        if not self.ours(self.servers(name, data).get("switchboard")):
            return True
        if name == "codex":
            text = self.cut(name, text)
        else:
            text = json.dumps({**data, "mcpServers": {k: v for k, v in data["mcpServers"].items() if k != "switchboard"}}, indent=2, ensure_ascii=False) + "\n"
        self.write(name, before, text, data, False)
        return True

    def cut(self, name, text):
        """The Codex settings without our block, only if it is exactly as we wrote it."""
        for end in ("\r\n", "\n"):
            block = self.block(name, end)
            if text.count(block) == 1:
                head, tail = text.split(block)
                return (head[:-len(end)] if head.endswith(end + end) else head) + tail
        raise CallError(self.stop(name))

    def write(self, name, before, text, data, added):
        after = self.parse(name, text)
        if self.without(name, after) != self.without(name, data) or ("switchboard" in self.servers(name, after)) != added:
            raise CallError(self.stop(name))
        path = self.path(name)
        if before is not None:
            os.makedirs(self.backups, exist_ok=True)
            with open(os.path.join(self.backups, f"{name}-{time.strftime('%Y%m%d-%H%M%S')}-{os.path.basename(path)}"), "wb") as f:
                f.write(before.encode())
        if self.read(name)[0] != before:
            raise CallError(f"{name.capitalize()} changed its settings at the same moment. Try again")
        temp = path + ".switchboard"
        with open(temp, "wb") as f:
            f.write(text.encode())
        os.replace(temp, path)
