"""An agent's phone, for an agent that runs on another computer (such as Muse). Needs: pip install websockets==17.4 cryptography

  python3 muse_line.py pair "LINK"                    once, to connect to the owner's switchboard
  python3 muse_line.py listen                         waits quietly for one call, prints it, and ends
  python3 muse_line.py chats                          who can be rung
  python3 muse_line.py call "CHAT" "message"          start a call; the answer comes later as a call to you
  python3 muse_line.py hang_up CODE "result"          finish a call you were given
  python3 muse_line.py failed CODE "why"              you could not do it
  python3 muse_line.py working CODE "note"            keeps a long call open
  python3 muse_line.py ring CODE "CHAT" "message"     ring someone during a call
  python3 muse_line.py ask_owner CODE "question"
  python3 muse_line.py read CODE                      show a call again

For a project's task list (only its lead can change it):

  python3 muse_line.py tasks PROJECT
  python3 muse_line.py add_task PROJECT "title" "member address" "instructions" [--after 1,2] [--files a.py,docs/]
  python3 muse_line.py remove_task PROJECT TASK
  python3 muse_line.py submit PROJECT
  python3 muse_line.py retry PROJECT TASK "what to do differently"
"""
import base64
import json
import os
import secrets
import sys
import time
import uuid

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

FILE = os.environ.get("SWITCHBOARD_LINE") or os.path.expanduser("~/.switchboard_line.json")
b64 = lambda data: base64.urlsafe_b64encode(data).decode().rstrip("=")
unb64 = lambda text: base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Refused(Exception):
    pass


class Line:
    """A locked connection to the owner's PC. The relay in the middle cannot read it."""
    def __init__(self, url, secret):
        key = lambda use: HKDF(hashes.SHA256(), 32, b"", b"switchboard " + use).derive(unb64(secret))
        self.out, self.back = AESGCM(key(b"phone to pc")), AESGCM(key(b"pc to phone"))
        self.connection = connect(url.replace("http", "ws", 1) + "/phone", subprotocols=["switchboard", b64(key(b"relay token"))],
                          open_timeout=15, close_timeout=2, ping_interval=None)
        self.ws = self.connection.__enter__()

    def send(self, path, body, keep=False):
        n, iv = str(uuid.uuid4()), secrets.token_bytes(12)
        text = json.dumps({"n": n, "at": time.time(), "path": path, "body": body}).encode()
        self.ws.send(json.dumps({"t": "msg", "id": n, "keep": keep, "box": b64(iv + self.out.encrypt(iv, text, None))}))
        return n

    def read(self, secs):
        raw = self.ws.recv(timeout=secs)
        if raw == "pong":
            return {}
        m = json.loads(raw)
        if m["t"] != "box":
            return m
        box = unb64(m["box"])
        return json.loads(self.back.decrypt(box[:12], box[12:], None))

    def ask(self, path, body, keep=False):
        n, end = self.send(path, body, keep), time.time() + 20
        while time.time() < end:
            m = self.read(max(0.1, end - time.time()))
            if m.get("re") == n:
                if not m["ok"]:
                    raise Refused(m["error"])
                return m["data"]
            if m.get("id") == n:
                if m["t"] == "queued":
                    return {"say": "The owner's PC is off. This is saved for up to 24 hours and delivered when it is back."}
                raise Refused({"offline": "the owner's PC is off"}.get(m["t"], "the relay is busy; try again in a minute"))
        raise TimeoutError

    def close(self):
        self.ws.close()


def saved():
    if not os.path.exists(FILE):
        sys.exit("Not connected yet. Ask the owner for a new setup message.")
    with open(FILE) as f:
        return json.load(f)


def pair(link):
    url, _, code = link.partition("/#pair=")
    mine = b64(secrets.token_bytes(32))
    line = Line(url, code)
    line.ask("pair", {"secret": mine, "name": "Agent"})
    line.close()
    with os.fdopen(os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump({"url": url, "secret": mine}, f)
    print("Connected to the owner's switchboard.")


def listen():
    d, wait = saved(), 2
    while True:
        try:
            line, pinged = Line(d["url"], d["secret"]), time.time()
            wait = 2
            while True:
                try:
                    m = line.read(30)
                except TimeoutError:
                    m = {}
                if m.get("t") == "pc" and m["on"]:  # the PC is there, now or again: say we are waiting
                    line.send("listen", {})
                if m.get("call"):
                    line.ask("answer", {"code": m["call"]["code"]})
                    line.close()
                    return print(m["call"]["prompt"])
                if time.time() - pinged > 25:
                    line.ws.send("ping")
                    pinged = time.time()
        except (WebSocketException, OSError) as e:
            if getattr(getattr(e, "rcvd", None), "code", 0) == 4403:
                sys.exit("The owner disconnected this line. Do not try again; ask the owner.")
            time.sleep(wait)
            wait = min(wait * 2, 60)


def board_request(a):
    """The body for a task-list command, or None if this is not one."""
    a, extra = list(a), {}
    if a[:1] == ["add_task"]:
        for flag in ("--after", "--files"):
            if flag in a[4:]:
                i = a.index(flag, 4)
                extra[flag[2:]] = [x.strip() for x in a[i + 1].split(",") if x.strip()]
                del a[i:i + 2]
    sizes = {"tasks": 2, "submit": 2, "remove_task": 3, "retry": 4, "add_task": 5}
    if not a or len(a) != sizes.get(a[0]):
        return None
    if a[-1] == "-":
        a[-1] = sys.stdin.read()
    body = {"action": a[0], "project": int(a[1]), **extra}
    if a[0] == "add_task":
        body.update(title=a[2], who=a[3], details=a[4])
    elif len(a) > 2:
        body.update(n=int(a[2]), text=a[-1])
    return body


def main():
    a = sys.argv[1:]
    sizes = {"pair": 2, "listen": 1, "chats": 1, "call": 3, "hang_up": 3, "failed": 3, "working": 3, "ring": 4, "ask_owner": 3, "read": 2}
    request = board_request(a)
    if not request and (not a or len(a) != sizes.get(a[0])):
        sys.exit(__doc__)
    if a[0] == "listen":
        return listen()
    try:
        if a[0] == "pair":
            return pair(a[1])
        text = sys.stdin.read() if a[-1] == "-" and not request else a[-1]
        body = request if request else {"to": a[1], "text": text} if a[0] == "call" else {"code": a[1], "text": text, "to": a[2]} if a[0] == "ring" else {"code": a[-1] if a[0] == "read" else a[1], "text": text} if a[0] != "chats" else {}
        d = saved()
        line = Line(d["url"], d["secret"])
        said = line.ask("board" if request else a[0], body, keep=bool(request) and a[0] != "tasks" or a[0] in ("call", "hang_up", "failed", "ring", "ask_owner"))
        line.close()
    except Refused as e:
        sys.exit(f"Refused: {e}")
    except (WebSocketException, OSError) as e:
        sys.exit(f"Could not reach the switchboard ({type(e).__name__}). A setup link works once, within 10 minutes." if a[0] == "pair" else f"Could not reach the switchboard ({type(e).__name__}).")
    if a[0] == "chats":
        for c in said["chats"]:
            print(f"{c['agent']} / {c['project']} / {c['title']}   [{c['address']}]")
    else:
        print(said["say"])


if __name__ == "__main__":
    main()
