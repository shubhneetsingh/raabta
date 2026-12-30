"""Opens an agent's app when a call is waiting and its line is not connected."""
import os
import subprocess
import threading
import time


def is_running(app):
    if app.startswith("shell:"):  # an app from the Store has no fixed path, only its package name
        out = subprocess.run(["tasklist", "/APPS", "/NH"], capture_output=True, text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW).stdout
        return app.split("\\")[-1].split("_")[0].lower() + "_" in out.lower()
    name = os.path.basename(app)
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"], capture_output=True, text=True, errors="replace",
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return name.lower() in out.lower()


def open_app(app):
    # Through explorer, as if you had clicked it: the app then keeps running even if the switchboard is stopped.
    subprocess.Popen(["explorer.exe", app if "://" in app else os.path.normpath(app)])


def signed_in():
    """Seconds since you signed in to Windows. The desktop starts at that moment."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command", "((Get-Date) - (Get-Process explorer | Sort-Object StartTime | Select-Object -First 1).StartTime).TotalSeconds.ToString([cultureinfo]::InvariantCulture)"],
                         capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return float(out)


class AppOpener(threading.Thread):
    QUIET = 40       # seconds without contact before the line counts as disconnected (it normally calls every 20)
    WAIT = 180       # seconds to give the app to start before trying again
    FRESH = 600      # the switchboard starts within these seconds after you sign in
    MAX_OPENS = 3    # then stop and tell the owner, until the line connects again

    def __init__(self, log, agent, app, say, now=time.time, running=is_running, launch=open_app, since=signed_in, help="", link=""):
        super().__init__(daemon=True)
        self.log, self.agent, self.say, self.now = log, agent, say, now
        self.app = os.path.expandvars(app)
        self.running, self.launch, self.since = running, launch, since
        self.where = link if callable(link) else lambda: link
        self.help = help or "check RAABTA on its Automations page"
        self.seen = now()  # allow a connected app time to make contact after the switchboard starts
        self.opened, self.opens, self.told = 0, 0, False
        self.heard = False  # whether its line has been connected at all

    @property
    def link(self):
        """Opens the very chat that listens, also when the app is open already."""
        return self.where()

    def contact(self):
        self.seen, self.opens, self.told, self.heard = self.now(), 0, False, True

    def after_sign_in(self):
        """The PC was restarted: open the app again without waiting for a call. Not when only the switchboard was restarted."""
        if self.since() > self.FRESH or self.log.paused() or self.heard or self.running(self.app) and not self.link:
            return
        self.opened, self.opens = self.now(), 1
        self.say(f"you signed in: opening {self.agent}")
        self.launch(self.link or self.app)

    def run(self):
        try:
            time.sleep(8)  # Windows is busy right after signing in
            self.after_sign_in()
        except Exception as e:
            self.say(f"could not open {self.agent} after signing in: {type(e).__name__}: {e}")
        while True:
            try:
                self.check()
            except Exception as e:
                self.say(f"could not open {self.agent}: {type(e).__name__}: {e}")
            time.sleep(5)

    def check(self):
        now = self.now()
        waiting = self.log.waiting(self.agent)
        if not waiting or self.log.paused() or now - self.seen < self.QUIET or now - self.opened < self.WAIT:
            return
        if self.running(self.app) and (not self.link or self.opens >= self.MAX_OPENS):
            problem = f"{self.agent} is open but its phone line is off; {self.help}"
        elif self.opens >= self.MAX_OPENS:
            problem = f"{self.agent} was opened {self.opens} times but its phone line did not connect"
        else:
            self.opened, self.opens = now, self.opens + 1
            self.say(f"call {waiting[0]['id']} is waiting: opening {self.agent}")
            self.launch(self.link or self.app)
            return
        if not self.told:
            self.told = True
            self.say(problem)
            self.log.add_note(waiting[0]["id"], problem)
