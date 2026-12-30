"""Lets an open Claude chat take its own calls. Waiting uses no AI and no allowance.

  python listen.py          waits until Claude is rung, prints the call, and ends

A Claude desktop chat runs this in the background. When it ends, the app wakes that same chat, which
does the work, hangs up with phone.py, and starts this again. Only one chat can listen at a time.

  python listen.py --begin CODE  the first time: this chat becomes the operator, the one that passes calls on, and listens.
                            The code comes from the button Connect in RAABTA and works once
  python listen.py --hook   the Claude app runs this by itself when a chat of this folder opens or finishes a turn
                            (.claude/settings.local.json). If nobody listens, it wakes the operator chat to start the listener (exit code 2).
"""
import ctypes
import json
import msvcrt
import os
import sys
import time
import urllib.error
import urllib.request

from core import HERE, OWNER, load_config, phone_command
from listening import is_listening
from phone import send

DATA = os.environ.get("SWITCHBOARD_DATA") or os.path.join(HERE, "data")
AGENT = "claude"


def claude_above():
    """A handle on the Claude program that started this one, so that a listener never outlives its chat."""
    from ctypes import wintypes as w

    class Entry(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                    ("parent", w.DWORD), ("base", w.LONG), ("flags", w.DWORD), ("name", ctypes.c_wchar * 260)]
    k = ctypes.WinDLL("kernel32")
    k.CreateToolhelp32Snapshot.restype = k.OpenProcess.restype = w.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, ctypes.c_void_p]
    snap, e, all_ = w.HANDLE(k.CreateToolhelp32Snapshot(2, 0)), Entry(), {}
    e.size = ctypes.sizeof(Entry)
    more = k.Process32FirstW(snap, ctypes.byref(e))
    while more:
        all_[e.pid] = (e.parent, e.name.lower())
        more = k.Process32NextW(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    pid, seen = os.getpid(), set()
    while pid in all_ and pid not in seen:
        seen.add(pid)
        if all_[pid][1] == "claude.exe":
            return k, w.HANDLE(k.OpenProcess(0x100000, False, pid))
        pid = all_[pid][0]
    return None


def gone(above):
    return bool(above) and above[0].WaitForSingleObject(above[1], 0) == 0


def wait(key, above=None):
    with open(os.path.join(HERE, "switchboard.config.json"), encoding="utf-8") as f:
        port = int(os.environ.get("SWITCHBOARD_PORT") or json.load(f)["port"])
    request = urllib.request.Request(f"http://127.0.0.1:{port}/next?agent={AGENT}&chat={os.environ.get('CLAUDE_CODE_HOST_SESSION_ID', '')}", headers={"X-Key": key})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while True:
        if gone(above):
            sys.exit(0)
        try:
            with opener.open(request, timeout=40) as r:
                call = json.load(r)
            if call:
                if gone(above):
                    sys.exit(0)  # not answered, so it rings again for the next listener
                return call
        except urllib.error.HTTPError as e:
            if e.code == 403:
                sys.exit("Refused: only the chat \"Switchboard operator\" takes Claude's calls.")
            time.sleep(5)
        except (OSError, ValueError):  # the switchboard is restarting
            time.sleep(5)


def note(text):
    with open(os.path.join(DATA, "hook.log"), "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")


COMMAND = phone_command().replace("python ", "python -B ", 1).replace("phone.py", "listen.py")
WAIT_HERE = (f"Run this as a normal command, not in the background, with timeout 86400000: {COMMAND}\n"
             "It waits until a call comes and then says which one to pass on. Pass it on, then run it again the same way, without ending your turn. "
             "Staying in the turn matters: after a restart of the PC, the Claude app continues only chats that were in the middle of their work.")


def hook():
    """Sees to it that the operator chat listens. Every other chat of this folder ends here at once.
    The chat runs the listener itself, inside its turn: the Claude app closes a quiet chat after 17 minutes, and after a restart
    of the PC it continues by itself only a chat that was cut off in the middle of its work."""
    given = json.loads(sys.stdin.read() or "{}")
    operator = load_config().get("operator")
    if not operator or os.environ.get("CLAUDE_CODE_HOST_SESSION_ID") != operator:
        sys.exit(0)
    time.sleep(float(os.environ.get("SWITCHBOARD_HOOK_WAIT", 5)))  # it may be starting it right now
    if is_listening():
        sys.exit(0)
    path, now = os.path.join(DATA, "hook.log"), time.time()
    try:
        with open(path, encoding="utf-8") as f:
            woken = [r for r in f.read().splitlines()[-20:] if r.endswith("start the listener") and now - time.mktime(time.strptime(r[:19], "%Y-%m-%d %H:%M:%S")) < 900]
    except OSError:
        woken = []
    if len(woken) >= 3:  # something is wrong: do not go on using the owner's limit. The owner gets an alert when a call waits
        note("nobody listens, but it was told three times: left alone")
        sys.exit(0)
    note(f"{given.get('hook_event_name')} {given.get('source') or ''}: told to start the listener")
    print(f"You are the Switchboard operator, and nobody listens for Claude's calls right now. {WAIT_HERE}", file=sys.stderr)
    sys.stderr.flush()
    sys.exit(2)


def begin(code):
    """The owner opened this chat to pass Claude's calls on. RAABTA checks that, and never replaces an operator that still exists."""
    with open(os.path.join(DATA, f"{AGENT}.key")) as f:
        send("/agent/begin", {"chat": os.environ.get("CLAUDE_CODE_HOST_SESSION_ID", ""), "invite": code}, f.read().strip())


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if not os.environ.get("CLAUDE_CODE_HOST_SESSION_ID"):  # in a plain window it would take a call that no Claude chat ever sees
        sys.exit("This only works inside a Claude chat. The chat \"Switchboard operator\" does it by itself: just open it in the Claude app")
    lock = open(os.path.join(DATA, f"{AGENT}.listening"), "a")  # let go by Windows if this program stops for any reason
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        sys.exit("Another chat is already listening for Claude.")
    with open(os.path.join(DATA, f"{AGENT}.key")) as f:
        call = wait(f.read().strip(), claude_above())
    send("/agent/answer", {"code": call["code"]})
    who = "the owner, from the app" if call["sender"] == OWNER else f"the agent {call['from']}, not the owner"
    phone = phone_command()
    if call.get("forward"):  # this chat is the operator: it passes the call on and does none of the work
        text = call["prompt"]
        if len(text) > 4000:  # too long to retype safely. What it is about always stays visible, for the safety check and for the owner
            about, m = f"{call['about']}\n" if call.get("about") else "", call["message"]
            text = (f"[Agent Switchboard] Call {call['id']} from {call['from']}.\n{about}\nMessage:\n{m[:1500]}{' ... (the rest is in the full call)' if len(m) > 1500 else ''}\n\n"
                    f"Before you start, read the full call with how to answer it: {phone} read {call['code']}")
        return print(f"PASS ON call {call['id']} (code {call['code']}) with SendMessage to: {call['forward']}\n"
                     f"If it cannot be delivered: {phone} failed {call['code']} \"Not delivered: <why>\"\nMessage, word for word:\n-----\n{text}\n-----\nThen listen again in the same turn, not in the background, with timeout 86400000.")
    print(f"CALL {call['id']} (task {call['task']}, {call['kind']}) from {who}\n\n{call['message']}\n\n"
          f"Hang up with the result: {phone} hang_up {call['code']} \"<short result>\"   (or - to read it from standard input)\n"
          f"Ring another agent:      {phone} ring {call['code']} <agent> \"<message>\"\n"
          f"Ask the owner:           {phone} ask_owner {call['code']} \"<question>\"\nThen listen again.")


if __name__ == "__main__":
    if "--hook" in sys.argv:
        hook()
    else:
        if "--begin" in sys.argv:
            begin((sys.argv[sys.argv.index("--begin") + 1:] or [""])[0])
        main()
