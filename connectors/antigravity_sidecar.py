"""Antigravity's phone receiver. Antigravity starts it as a sidecar; it waits for calls without using any AI."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("SWITCHBOARD_DATA") or os.path.join(ROOT, "data")
AGENT = "antigravity"
ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def request(path, body=None):
    with open(os.path.join(ROOT, "switchboard.config.json"), encoding="utf-8") as f:
        port = int(os.environ.get("SWITCHBOARD_PORT") or json.load(f)["port"])
    with open(os.path.join(DATA, f"{AGENT}.key")) as f:
        key = f.read().strip()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", None if body is None else json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "X-Key": key})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=40) as r:
        return json.load(r)


def agentapi():
    """The real program behind agentapi.bat. Going through the .bat would let cmd.exe alter the message text."""
    found = shutil.which("agentapi")
    if not found:
        raise RuntimeError("agentapi was not found")
    if found.lower().endswith((".bat", ".cmd")):
        with open(found, encoding="utf-8", errors="replace") as f:
            exe = re.search(r'"([^"]+\.exe)"', f.read())
        if not exe:
            raise RuntimeError("agentapi.bat has an unexpected format")
        return [exe.group(1), "agentapi"]
    return [found]


def deliver(call):
    chat = call["conversation"]
    if chat:
        args = ["send-message", f"--title=Call {call['id']}", chat, call["prompt"]]
    else:
        args = ["new-conversation", f"--model={call['model']}", "--title=Switchboard phone", call["prompt"]]
    r = subprocess.run(agentapi() + args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = {"error": (r.stderr or r.stdout or "no output").strip()}
    error = d.get("error") or (f"exit code {r.returncode}" if r.returncode else None)
    out = {"agent": AGENT, "id": call["id"], "ok": not error}
    if error:
        token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
        error = str(error).replace(token, "<hidden>") if token else str(error)
        out.update(error=error[:400], lost_conversation=bool(chat) and "not found" in error.lower())
    elif not chat:
        out["conversation"] = ID.search(json.dumps(d["response"])).group(0)
    return out


def main():
    while True:
        try:
            call = request(f"/next?agent={AGENT}")
            if call:
                try:
                    report = deliver(call)
                except Exception as e:
                    report = {"agent": AGENT, "id": call["id"], "ok": False, "error": f"{type(e).__name__}: {e}"[:400]}
                print("call", call["id"], "delivered" if report["ok"] else report["error"], flush=True)
                request("/delivered", report)
        except Exception as e:  # switchboard not running yet: wait and try again
            print("waiting for the switchboard:", type(e).__name__, file=sys.stderr, flush=True)
            time.sleep(10)


if __name__ == "__main__":
    main()
