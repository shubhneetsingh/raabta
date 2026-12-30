"""Your controls.

  python owner.py app                      open the app on this PC, signed in
  python owner.py devices                  signed-in devices
  python owner.py unpair NUMBER            sign a device out
  python owner.py relay on ADDRESS         connect this PC to the relay, for phones
  python owner.py relay off | status       disconnect it, or see how it is doing
  python owner.py calls                    recent calls, and what is waiting for you
  python owner.py ring AGENT "message"     ring one agent
  python owner.py ring "CHAT NAME" "message"  ring one chat
  python owner.py ring all "message"       ring every agent
  python owner.py reply NUMBER "answer"    answer an agent's question
  python owner.py approve NUMBER           let a held call go through
  python owner.py cancel NUMBER            drop a waiting call
  python owner.py pause | resume           stop or restart all ringing
"""
import os
import sys
import webbrowser

from core import load_config
from phone import HERE, send

DATA = os.environ.get("SWITCHBOARD_DATA") or os.path.join(HERE, "data")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = sys.argv[1:]
    sizes = {"app": 1, "devices": 1, "unpair": 2, "calls": 1, "ring": 3, "reply": 3, "approve": 2, "cancel": 2, "pause": 1, "resume": 1}
    if a[:1] == ["relay"] and (a[1:] in (["on"], ["off"], ["status"]) or (len(a) == 3 and a[1] == "on")):
        sizes["relay"] = len(a)
    if not a or len(a) != sizes.get(a[0]):
        sys.exit(__doc__)
    try:
        with open(os.path.join(DATA, "owner.key")) as f:
            key = f.read().strip()
    except FileNotFoundError:
        sys.exit("Start the switchboard once first.")
    if a[0] == "app":
        port = int(os.environ.get("SWITCHBOARD_PORT") or load_config()["port"])
        code = send("/owner/pair", {}, key)["code"]
        webbrowser.open(f"http://127.0.0.1:{port}/#pair={code}")  # works once, within 10 minutes
        print("Opening the app in your browser.")
    elif a[0] == "relay":
        d = send("/relay", key=key) if a[1] == "status" else send("/owner/relay", {"on": a[1] == "on", "url": (a[2:] or [None])[0]}, key)
        if d.get("missing"):
            sys.exit("The relay parts are not installed.")
        print(f"Relay {'on' if d['on'] else 'off'}, {'connected' if d['connected'] else 'not connected'}"
              f"{': ' + d['problem'] if d['on'] and d['problem'] else ''}. Address: {d['url'] or 'none'}")
        for p in d["phones"]:
            print(f"  phone {p['id']}: {p['name']}")
    elif a[0] == "devices":
        for d in send("/devices", key=key)["devices"]:
            print(f"{d['id']:>4}  {d['name']}")
    elif a[0] == "calls":
        d = send("/calls", key=key)
        if d["paused"]:
            print("ALL RINGING IS PAUSED")
        for c in d["calls"]:
            print(f"{c['id']:>4}  task {c['task']:<4} {c['sender']} -> {c['receiver']}  [{c['state']}]"
                  f"{'  ' + c['note'] if c['note'] else ''}\n      {c['message'][:160]!r}"
                  + (f"\n      result: {c['result'][:300]!r}" if c["result"] else ""))
    elif a[0] == "ring":
        for agent in (load_config()["agents"] if a[1] == "all" else [a[1]]):
            print(f"Call {send('/owner/ring', {'to': agent, 'text': a[2]}, key)['id']}: ringing {agent}")
    else:
        body = {"id": int(a[1])} if len(a) > 1 else {}
        if len(a) > 2:
            body["text"] = a[2]
        send("/owner/" + a[0], body, key)
        print("OK")


if __name__ == "__main__":
    main()
