"""The phone agents use. The code comes with each call and only works for that call.

  python phone.py answer CODE
  python phone.py hang_up CODE "result"        (- reads the result from standard input)
  python phone.py ring CODE "AGENT OR CHAT" "message"     ring someone during a call
  python phone.py ask_owner CODE "question || answer 1 || answer 2"     the answers become buttons; without them it is yes or no; "question || in my chat" if only a yes typed in your chat counts
  python phone.py read CODE                    shows a call again
  python phone.py failed CODE "why"            the call could not be passed on

A chat can also start a call of its own, without a code. It is rung back with the result.

  python phone.py search WORDS                 finds old calls of yours and of your projects
  python phone.py working CODE "note"          keeps a long call open

For a project's task list (only its lead can change it):

  python phone.py tasks PROJECT
  python phone.py add_task PROJECT "title" "member address" "instructions" [--after 1,2] [--files a.py,docs/]
  python phone.py remove_task PROJECT TASK
  python phone.py submit PROJECT               asks the owner for an OK
  python phone.py retry PROJECT TASK "what to do differently"
  python phone.py chats [words]                who can be rung
  python phone.py call "AGENT OR CHAT" "message"
                                               only "claude" or "antigravity": its chat for this same project folder
  python phone.py project                      this chat's projects, who is in them, and whether they work by themselves
  python phone.py join CODE                    a newly opened chat takes the call that was waiting for it
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))


def send(path, body=None, key="", timeout=30):
    with open(os.path.join(HERE, "raabta.config.json"), encoding="utf-8") as f:
        port = int(os.environ.get("RAABTA_PORT") or json.load(f)["port"])
    if body is not None:  # one number for all tries, so that a second one is not taken for a new request
        body = {**body, "req": uuid.uuid4().hex}
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", None if body is None else json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "X-Key": key})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    off = True  # nobody took it, so nothing can have gone through
    for left in range(5, -1, -1):
        try:
            with opener.open(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit("Refused: " + json.load(e)["error"])
        except OSError as e:  # a full PC answers late, and a restart takes a few seconds
            off = off and isinstance(getattr(e, "reason", e), ConnectionRefusedError)
            if not off and left < 4:  # it did take the request: no need to wait for it again and again
                break
        if left:
            time.sleep(3)
    sys.exit("RAABTA doesn't answer right now. It is starting again or this PC is full, and it comes back by itself. Nothing was sent: run exactly the same command again in 3 minutes, and tell the owner only if it still fails after 15" if off else "RAABTA is very slow right now, but it is running. What you asked for has probably gone through, so don't send it again in other words. "
             "Go on with something else. If you have to be sure, run exactly the same command again in a few minutes")


def me():
    """Which chat is running this: (agent, chat id). Both apps put their chat's id in the environment."""
    if os.environ.get("CLAUDE_CODE_HOST_SESSION_ID"):
        return "claude", os.environ["CLAUDE_CODE_HOST_SESSION_ID"]
    return "antigravity", os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "")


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
        a[-1] = sys.stdin.buffer.read().decode("utf-8")
    body = {"action": a[0], "project": int(a[1]), **extra}
    if a[0] == "add_task":
        body.update(title=a[2], who=a[3], details=a[4])
    elif len(a) > 2:
        body.update(n=int(a[2]), text=a[-1])
    return body


def key_of(agent):
    with open(os.path.join(os.environ.get("RAABTA_DATA") or os.path.join(HERE, "data"), f"{agent}.key")) as f:
        return f.read().strip()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if a[:1] == ["whoami"]:  # for setting up: the names, never the values
        return print(me()[0], bool(me()[1]), sorted(k for k in os.environ if "ANTIGRAVITY" in k or "CONVERSATION" in k or "TRAJECTORY" in k or "CASCADE" in k))
    if a[:1] == ["chats"]:
        words = " ".join(a[1:]).lower().split()
        found = send("/chats", key=key_of(me()[0]))
        for c in found["chats"]:
            nick = found.get("nicknames", {}).get(c["agent"])
            row = f"{c['agent']}{f' ({nick})' if nick else ''} / {c['project']} / {c['title']}"
            if all(w in row.lower() for w in words):
                print(f"{row}   [{c['address']}]")
        return None
    if a[:1] == ["call"] and len(a) == 3:
        agent, chat = me()
        text = sys.stdin.buffer.read().decode("utf-8") if a[2] == "-" else a[2]
        return print(send("/agent/call", {"agent": agent, "chat": chat, "to": a[1], "text": text}, key_of(agent))["say"])
    if a == ["project"]:
        agent, chat = me()
        return print(send("/agent/project", {"agent": agent, "chat": chat}, key_of(agent))["say"])
    if a[:1] == ["join"] and len(a) == 2:
        agent, chat = me()
        return print(send("/agent/join", {"agent": agent, "chat": chat, "code": a[1]}, key_of(agent))["say"])
    if a[:1] == ["search"] and len(a) > 1:
        agent, chat = me()
        found = send("/agent/search", {"agent": agent, "chat": chat, "words": " ".join(a[1:])}, key_of(agent))["found"]
        for c in found:
            print(f"Call {c['id']}, {time.strftime('%d %b %H:%M', time.localtime(c['when']))}, {c['sender']} to {c['receiver']}: {c['text']}")
        return print("" if found else "Nothing found in your own calls and projects.")
    request = board_request(a)
    if request:
        agent, chat = me()
        return print(send("/agent/board", {"agent": agent, "chat": chat, **request}, key_of(agent))["say"])
    sizes = {"answer": 2, "working": 3, "read": 2, "failed": 3, "hang_up": 3, "ring": 4, "ask_owner": 3}
    if not a or len(a) != sizes.get(a[0]):
        sys.exit(__doc__)
    if a[0] not in ("answer", "read") and a[-1] == "-":
        a[-1] = sys.stdin.buffer.read().decode("utf-8")
    body = {"code": a[1], "text": a[-1]}
    if a[0] == "ring":
        body["to"] = a[2]
    print(send("/agent/" + a[0], body)["say"])


if __name__ == "__main__":
    main()
