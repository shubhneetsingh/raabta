"""Gives your phone its own line to this PC, through your own free Cloudflare account. Double-click "Connect my phone".

It puts the small program in the folder "relay" and the app in the folder "app" into your account. Messages are locked on this PC and on your phone;
Cloudflare can't read them. Run it again after an update, so that your phone gets the new app too.
"""
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RELAY = os.path.join(HERE, "relay")
DATA = os.environ.get("SWITCHBOARD_DATA") or os.path.join(HERE, "data")
ADDRESS = re.compile(r"https://[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev")


def tool(name):
    found = shutil.which(name)
    if not found:
        sys.exit("\nThis needs Node.js, a free program. Install it from nodejs.org, then start this again.\n")
    return found


def wrangler(*a, **more):
    """Cloudflare's own program, which npm put into the folder "relay"."""
    env = {**os.environ, "WRANGLER_SEND_METRICS": "false"}
    return subprocess.run([tool("node"), os.path.join(RELAY, "node_modules/wrangler/bin/wrangler.js"), *a], cwd=RELAY, env=env, text=True, encoding="utf-8", errors="replace", **more)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not os.path.exists(os.path.join(DATA, "relay.key")):
        sys.exit('\nStart "Set up RAABTA" first.\n')
    if not os.path.isdir(os.path.join(HERE, "lib", "websockets")):
        sys.exit('\nStart "Set up RAABTA" again first, with internet: the parts for the phone are still missing.\n')
    print("Getting Cloudflare's program ...")
    if subprocess.run([tool("npm"), "ci", "--no-audit", "--no-fund", "--loglevel=error"], cwd=RELAY).returncode:
        sys.exit("\nThat didn't work. Check your internet connection and start this again.\n")
    who = wrangler("whoami", capture_output=True)
    if who.returncode or "not authenticated" in ((who.stdout or "") + (who.stderr or "")).lower():
        print("\nYour browser opens now. Sign in to Cloudflare there, or make a free account, and allow it.\n")
        if wrangler("login").returncode:
            sys.exit("\nThe sign-in was not finished. Start this again when you are ready.\n")
    print("Putting your line online ...")
    done = wrangler("deploy", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    address = ADDRESS.search(done.stdout or "")
    if done.returncode or not address:
        sys.exit("\nCloudflare did not accept it. It said:\n" + (done.stdout or "")[-1500:])
    with open(os.path.join(DATA, "relay.key")) as f:  # goes in unseen, never on the command line
        if wrangler("secret", "put", "PC_SECRET", input=f.read().strip(), stdout=subprocess.DEVNULL).returncode:
            sys.exit("\nYour line is online but has no key yet. Start this again.\n")
    owner = [sys.executable, "-B", os.path.join(HERE, "owner.py")]
    if subprocess.run([*owner, "relay", "on", address[0]], capture_output=True).returncode:
        sys.exit('\nYour line is online, but RAABTA isn\'t running on this PC. Start "Set up RAABTA", then this again.\n')
    for _ in range(30):
        if "Relay on, connected" in subprocess.run([*owner, "relay", "status"], capture_output=True, text=True).stdout:
            print('\nYour line works. On this PC, open RAABTA, go to Settings, choose "Add a phone" and scan the code with your phone.\n'
                  "On the phone, add the page to your home screen, and switch on the alerts under Settings.\n")
            return
        time.sleep(2)
    print("\nYour line is online, but this PC isn't connected to it yet. Look under Settings in a few minutes.\n")


if __name__ == "__main__":
    main()
