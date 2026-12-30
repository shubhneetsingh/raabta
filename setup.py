"""Sets RAABTA up on this PC. Double-click "Set up RAABTA", or run it again after an update: it repairs what is missing and keeps your data.

  python setup.py            set up, or update
  python setup.py --remove   take RAABTA out of Windows, Claude and Antigravity again. Your data stays in this folder

What it changes outside this folder: one task in Windows (starts RAABTA when you sign in, with normal rights), one skill for Claude,
and one skill and one helper for Antigravity. It uses no administrator rights and sends nothing about you.
"""
import glob
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MARK = "[Agent Switchboard]"  # in our own skill, so that somebody else's is never replaced


class Stop(Exception):
    """Something only the person can solve, said in plain words."""


def quiet(*command, **more):
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **more)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


class Setup:
    def __init__(self, home=None, run=quiet, say=print):
        self.home, self.run, self.say = home or os.path.expanduser("~"), run, say
        self.data = os.environ.get("SWITCHBOARD_DATA") or os.path.join(HERE, "data")

    # ---- 1. this PC
    def python(self):
        if os.name != "nt":
            raise Stop("This version of RAABTA runs on Windows only.")
        if sys.version_info < (3, 11) or sys.maxsize < 2 ** 32:
            raise Stop("RAABTA needs Python 3.11 or newer, 64-bit. Install it from python.org, then start this again.")
        self.pythonw = os.path.join(sys.base_prefix, "pythonw.exe")  # starts RAABTA without a window
        if "windowsapps" in sys.base_prefix.lower() or not os.path.exists(self.pythonw):
            raise Stop("RAABTA needs the Python from python.org. The one from the Microsoft Store is not enough. Install it from python.org, tick \"Add python.exe to PATH\", then start this again.")
        seen = self.run("python", "-c", "import sys; print(sys.version_info >= (3, 11))")
        if seen.stdout.strip() != "True":  # the AIs run "python ...", so that has to work too
            raise Stop('The command "python" doesn\'t start Python 3.11 or newer. Install Python again from python.org and tick "Add python.exe to PATH".')

    def parts(self):
        """Three small libraries, from Python's own library site, kept inside this folder. Only the phone needs them."""
        lib = os.path.join(HERE, "lib")
        test = [sys.executable, "-c", f"import sys; sys.path.insert(0, {lib!r}); import websockets, segno; from cryptography.hazmat.primitives.ciphers.aead import AESGCM"]
        if self.run(*test).returncode == 0:
            return
        self.say("Getting three small parts from pypi.org ...")
        r = self.run(sys.executable, "-m", "pip", "install", "--quiet", "--no-cache-dir", "--disable-pip-version-check", "--no-input", "--only-binary=:all:", "--upgrade", "--target", lib, "-r", os.path.join(HERE, "requirements.txt"))
        if r.returncode or self.run(*test).returncode:
            self.say('The parts could not be loaded, so RAABTA works on this PC only for now. For your phone, start "Set up RAABTA" again when you have internet.\n' + r.stderr[-300:])

    # ---- 2. what belongs to this person
    def found(self):
        """Which of the two apps are on this PC."""
        ask = "Get-AppxPackage *claude* | Select-Object -First 1 | ForEach-Object { $_.PackageFamilyName + '!' + @((Get-AppxPackageManifest $_).Package.Applications.Application.Id)[0] }"
        store = self.run("powershell", "-NoProfile", "-Command", ask).stdout.strip()
        self.store = "shell:AppsFolder\\" + store if re.fullmatch(r"[\w.-]+![\w.-]+", store) else ""  # what opens it on this PC
        return {"claude": bool(self.store) or bool(glob.glob(os.path.join(self.home, "AppData/Local/Claude-Data/*"))),
                "antigravity": os.path.exists(os.path.join(self.home, "AppData/Local/Programs/antigravity/Antigravity.exe")) or os.path.isdir(os.path.join(self.home, ".gemini/antigravity"))}

    def settings(self, found):
        from core import keep_settings, own_settings
        first = not own_settings()
        os.makedirs(self.data, exist_ok=True)
        mine = own_settings().get("agents", {})
        now = {n: {**({"off": False} if mine.get(n, {}).get("off") else {}), **({"app": self.store} if n == "claude" and self.store else {})} for n, there in found.items() if there}
        if not first and any(now.values()):  # an app that was installed since, or a new place of the Claude app
            keep_settings(agents={n: v for n, v in now.items() if v})
        if first:
            keep_settings(agents={n: {"off": not there, **({"app": self.store} if n == "claude" and self.store else {})} for n, there in found.items()})
            who = re.search(r"S-1-5-[\d-]+", self.run("whoami", "/user", "/fo", "csv", "/nh").stdout)
            if who:  # calls and keys: only for this person, Windows itself and its administrators
                self.run("icacls", self.data, "/inheritance:r", "/grant:r", f"*{who[0]}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F")

    # ---- 3. the AI apps
    def skill(self, folder):
        path = os.path.join(self.home, folder, "switchboard/SKILL.md")
        old = read(path)
        if old and MARK not in old:
            self.say(f"There is another skill called switchboard in {folder}, so RAABTA's was not added.")
            return
        from core import phone_command
        write(path, read(os.path.join(HERE, "skill/switchboard/SKILL.md")).replace("{{PHONE}}", phone_command()))

    def claude(self):
        self.skill(".claude/skills")
        from listen import COMMAND
        path = os.path.join(HERE, ".claude/settings.local.json")
        if not os.path.exists(path):  # only for chats in this folder: tells the operator chat to listen again if it stopped
            hook = [{"hooks": [{"type": "command", "command": COMMAND + " --hook", "asyncRewake": True, "timeout": 2000000}]}]
            write(path, json.dumps({"env": {"BASH_MAX_TIMEOUT_MS": "86400000"}, "hooks": {"SessionStart": hook, "Stop": hook}}, indent=2) + "\n")

    def antigravity(self):
        self.skill(".gemini/config/skills")
        from core import phone_command
        here, room = HERE.replace("\\", "/"), HERE.replace("\\", "/") + "/playground"
        # on Windows, Antigravity wants the whole line. No sign that could add a second command to it is let through
        self.rule = "regex:" + re.sub(r"([.()\[\]{}+*?^$|])", r"\\\1", phone_command()) + r"( [^;&|<>`$(){}\r\n]*)?"
        os.makedirs(room, exist_ok=True)
        path = os.path.join(self.home, ".gemini/config/sidecars/switchboard/sidecar.json")
        if read(path) and "antigravity_sidecar.py" not in read(path):
            self.say("Antigravity has another helper called switchboard, so RAABTA's was not added.")
            return
        write(path, json.dumps({
            "command": re.sub(r"pythonw\.exe$", "python.exe", sys.executable, flags=re.I).replace("\\", "/"), "args": [here + "/connectors/antigravity_sidecar.py"],
            "restart_policy": "always", "display_name": "RAABTA", "description": "Antigravity's phone line. Waits for calls from RAABTA on this PC and wakes the agent when one arrives.",
            "agent_permissions": {"workspace_uris": [pathlib.PureWindowsPath(room).as_uri()], "access_grants": [f"command({self.rule})", f"write_file({room})"]}}, indent=2) + "\n")

    # ---- 4. starting
    def port(self):
        from core import load_config
        return int(os.environ.get("SWITCHBOARD_PORT") or load_config()["port"])

    def up(self):
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{self.port()}/mode.json", timeout=3) as r:
                return json.load(r) == {"relay": False}
        except (OSError, ValueError):
            return False

    def ours(self):
        """The one that runs is the one in this folder: it knows this folder's key."""
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{self.port()}/devices", headers={"X-Key": read(os.path.join(self.data, "owner.key")).strip()})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5):
                return True
        except OSError:
            return False

    def start(self):
        r = self.run("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "autostart.ps1"), "-Python", self.pythonw)
        if r.returncode:
            raise Stop("Windows did not accept the task that starts RAABTA.\n" + r.stderr[-600:])
        for _ in range(60):
            if self.up() and self.ours():
                return
            time.sleep(1)
        raise Stop(f"RAABTA was set up but did not start. What went wrong is written in {os.path.join(self.data, 'switchboard.log')}")

    # ---- all of it
    def install(self):
        self.python()
        if self.up() and not self.ours():
            raise Stop("Another RAABTA is already running on this PC, from another folder. Remove that one first.")
        if self.up():  # an update: its files can't change while it runs
            self.run("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "autostart.ps1"), "-Stop")
        self.parts()
        found = self.found()
        self.settings(found)
        if found["claude"]:
            self.claude()
        if found["antigravity"]:
            self.antigravity()
        self.start()
        self.run(sys.executable, "-B", os.path.join(HERE, "owner.py"), "app")
        self.say("\nRAABTA is running, and it starts by itself when you sign in to Windows.\nIt has opened in your browser. What is left there:\n")
        if found["claude"]:
            self.say('  Claude:       open "AI apps" and click Connect. Claude opens with a message: send it, and choose "Always allow" for what it asks.')
        if found["antigravity"]:
            self.say("  Antigravity:  restart the Antigravity app and open Automations. Switch RAABTA on, and click Enable in the window \"Review permissions\".\n"
                     "                So that it doesn't ask for every call: Settings, Permissions, Terminal commands, Add, Allow, and paste this line:\n"
                     f"                {self.rule}")
        if not any(found.values()):
            self.say('  No AI app was found. Install Claude or Antigravity, open it once, then start "Set up RAABTA" again.')
        self.say('  Your phone:   double-click "Connect my phone" (optional).\n')

    def remove(self):
        self.run("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "autostart.ps1"), "-Remove")
        for folder, name, sign in ((".claude/skills/switchboard", "SKILL.md", MARK), (".gemini/config/skills/switchboard", "SKILL.md", MARK), (".gemini/config/sidecars/switchboard", "sidecar.json", "antigravity_sidecar.py")):
            path = os.path.join(self.home, folder)
            if sign in read(os.path.join(path, name)):
                os.remove(os.path.join(path, name))
                if not os.listdir(path):
                    os.rmdir(path)
        from app_settings import Settings
        for name in ("cursor", "codex"):
            try:
                done = Settings(self.home, os.path.join(self.data, "apps", "before")).remove(name)
            except Exception:
                done = False
            if not done:
                self.say(f"In the MCP settings of {name.capitalize()}, please take out RAABTA's entry yourself. It is called switchboard.")
        self.say(f"RAABTA is stopped and taken out of Windows, Claude and Antigravity.\nYour calls and settings are still in {self.data}. Delete the RAABTA folder if you don't need them any more.\n"
                 'In Claude, you can archive the chat "Switchboard operator". Your phone\'s line: on dash.cloudflare.com, under Workers & Pages, delete "raabta-line".')


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] not in ([], ["--remove"]):
        sys.exit(__doc__)
    try:
        Setup().remove() if sys.argv[1:] else Setup().install()
    except Stop as e:
        sys.exit(f"\n{e}\n")


if __name__ == "__main__":
    main()
