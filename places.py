"""Which folders on this PC belong to the owner's work with their AIs. Pictures for the app and file checks set by an AI stay inside them. No AI."""
import os
import time

from core import settings_path


def plain(path):
    """One way to write a path, with links followed, so that nothing gets out by a detour."""
    return os.path.normcase(os.path.realpath(path)).rstrip("\\/")


class Places:
    KEEP = 10  # seconds before the list of folders is made again

    def __init__(self, log, home=None):
        self.log, self.home, self.known = log, plain(home or log.book.home), (0, ())

    def wide(self, root):
        """A whole drive, or a folder with the owner's whole home in it, is no work folder, even if a chat was opened there."""
        return len(root) < 3 or root.startswith("\\\\") and root.count("\\") < 4 or (self.home + "\\").startswith(root + "\\")

    def roots(self):
        """(folders of work, where the apps put what a chat makes). Chats the owner kept out, and projects they removed, don't count."""
        at, roots = self.known
        if time.time() - at > self.KEEP:
            chats = [c for c in self.log.book.everything() if not c["out"]]
            work = [w["folder"] for w in self.log.works.all() if not w.get("hidden")] if self.log.works else []
            work += [f for c in chats for f in c.get("where", [])]
            made = [os.path.join(self.home, ".gemini/antigravity/brain", c["id"]) for c in chats if c["agent"] == "antigravity"] + [os.path.join(self.home, "AppData/Local/Temp/claude")]
            clean = lambda folders: tuple(dict.fromkeys(r for r in (plain(f) for f in dict.fromkeys(folders) if f and os.path.isabs(f)) if not self.wide(r)))
            roots = clean(work), clean(made)
            self.known = (time.time(), roots)
        return roots

    def ok(self, path, made=True):
        """made: also what a chat made in its app's own folder. For showing a picture to the owner, but not for a file check by an AI."""
        if str(path).replace("/", "\\").startswith("\\\\"):  # another computer: only looking there would already sign in to it
            return False
        real, (work, own) = plain(path), self.roots()
        if (real + "\\").startswith(plain(os.path.dirname(settings_path())) + "\\"):  # RAABTA's own keys and calls
            return False
        return any(real.startswith(r + "\\") for r in (work + own if made else work))
