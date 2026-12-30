"""Notices when the PC's memory is nearly full. Heavy jobs then wait in line until there is room again; everything else goes on. No AI."""
import ctypes
import re

from core import ADDED, OWNER, app_of, urgent

FULL, FREE = 93, 89  # percent of the memory in use: from here on it is full, and down here there is room again
LITTLE = 1200  # megabytes: a big PC with more than this left is not full, whatever the percentage says
EVERY, TIMES = 10, 3  # seconds between looks, and how many in a row have to agree: a short peak is normal
HEAVY = re.compile(
    r"\b(?:re-?)?render(?:ing|e|karo)?\b|\bblender\b|\bcomfy ?ui\b|\bstable diffusion\b|\bffmpeg\b|\bupscal\w+|\btranscod\w+|\btranscri(?:be|bing)\b"
    r"|\b(?:make|create|generate|export|cut|edit|produce|bana\w*)\b[^.!?\n]{0,40}\b(?:videos?|clips?|films?|images?|pictures?|animations?|voice-?overs?)\b"
    r"|\b(?:videos?|clips?|images?|animations?)\b[^.!?\n]{0,20}\bbana\w*"
    r"|\btrain(?:ing)?\b[^.!?\n]{0,20}\bmodels?\b|\bdocker (?:build|run|compose)\b|\b(?:start|run|boot|open)\b[^.!?\n]{0,30}\bemulator\b|\bgradle\b|\b(?:android|ios|production|release|full)\s+build\b|\bnpm (?:run build|ci|install)\b", re.I)
NOW = "The memory of this PC is nearly full right now. Start nothing heavy, such as a render, a video or a big build, and run only one thing at a time. Close programs that you started yourself and no longer need."


def memory():
    """Percent in use and megabytes left, or None where Windows can't be asked."""
    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "left", "a", "b", "c", "d", "e")]
    if not hasattr(ctypes, "windll"):
        return None
    s = Status()
    s.size = ctypes.sizeof(s)
    return (s.load, s.left >> 20) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None


class Room:
    def __init__(self, log, say=lambda text: None, read=memory):
        self.log, self.say, self.read = log, say, read
        self.full, self.count, self.at = False, 0, 0

    def step(self):
        """Called every second, looks every few seconds."""
        now = self.log.now()
        if 0 <= now - self.at < EVERY:
            return
        self.at, seen = now, self.read()
        if not seen:
            return
        other = seen[0] <= FREE or seen[1] > LITTLE if self.full else seen[0] >= FULL and seen[1] <= LITTLE
        self.count = self.count + 1 if other else 0
        if self.count >= TIMES:
            self.full, self.count = not self.full, 0
            self.say(f"the PC's memory is nearly full ({seen[0]}%), heavy jobs wait" if self.full else f"the PC has room again ({seen[0]}%)")

    def here(self, address):
        """Muse works on its own computer, so this PC does not matter to it."""
        return self.log.cfg["agents"].get(app_of(address), {}).get("connector") not in (None, "relay") and address != OWNER

    def held(self, call):
        """A heavy job that has not started yet. The owner can start it anyway."""
        return bool(self.full and call["state"] == "ringing" and not call["tries"] and not call["approved"] and call["kind"] in ("call", "task") and self.here(call["receiver"])
                    and not urgent(call) and not call["message"].lstrip().upper().startswith("READY:") and HEAVY.search(ADDED.split(call["message"])[0]))

    def tell(self, address):
        return NOW if self.full and self.here(address) else ""

    def anyway(self, call_id):
        self.log._set(self.log.get(int(call_id))["id"], approved=1)

    def due(self):
        """For the phone: once for each job that has waited for a while."""
        return [(f"room {c['id']}", "Your PC is nearly full, so a heavy job waits") for c in self.log._all("select * from calls where state='ringing' and tries=0 and created<?", self.log.now() - 600) if self.held(c)] if self.full else []
