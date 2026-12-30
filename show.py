"""Pictures, videos and sounds that a message mentions, made small enough for the owner's phone. No AI.

An AI only has to write where the file is, such as C:/work/scene.mp4. The phone never names a file itself: it can only ask for one
that is mentioned in a call. Only the owner's own devices can ask. ffmpeg makes the small versions; the files themselves are never changed."""
import base64
import ctypes
import glob
import hashlib
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import unquote

from core import CallError

KINDS = {**dict.fromkeys(("png", "jpg", "jpeg", "webp", "bmp"), "image"), **dict.fromkeys(("mp4", "webm", "mov", "mkv", "avi", "gif"), "video"),
         **dict.fromkeys(("mp3", "wav", "m4a", "ogg", "flac"), "sound")}
END = re.compile(r"\.(" + "|".join(KINDS) + r")(?![\w])", re.I)
START = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/](?![\\/])")
PART, PIECE = 300_000, 96_000  # bytes in one message, for this PC and for a phone; small pieces also arrive on a slow line
AHEAD = 6 * 3600  # files in calls of the last hours are made ready before you tap them
FULL = 25_000_000  # bytes a video for the phone may have
KEEP, ROOM = 14 * 86400, 2_000_000_000  # seconds and bytes the small versions may stay and take
TYPE = {"image": ("webp", "image/webp"), "video": ("mp4", "video/mp4"), "sound": ("m4a", "audio/mp4")}
HIDDEN, NORMAL, LOW = getattr(subprocess, "CREATE_NO_WINDOW", 0), 0x20, 0x4000  # made ahead: the owner's own work goes first. Tapped: somebody is waiting
NAME = re.compile(r"(?<![\w/\\:.-])((?:[\w.()-]+[/\\])*[\w()-][\w.()-]*\.(?:" + "|".join(KINDS) + r"))(?!\w)", re.I)


SAFE = lambda path: True  # the switchboard says which folders count as the owner's work; nothing outside them is shown


def mentions(text):
    """Where a text names such a file on this PC: [(start, end, path)]."""
    out, at = [], 0
    for m in START.finditer(text or ""):
        if m.start() < at:
            continue
        rest = re.split(r'[\r\n<>|*?"]', text[m.start():m.start() + 400], maxsplit=1)[0]
        for e in END.finditer(rest):  # a name may have spaces, so the first one that is really there counts
            raw = rest[:e.end()]
            path = next((p for p in (raw, unquote(raw)) if os.path.isfile(p) and SAFE(p)), None)
            if path:
                out.append((m.start(), m.start() + e.end(), path.replace("\\", "/")))
                at = m.start() + e.end()
                break
    return sorted(out + loose(text, out))


def loose(text, found):
    """Files named without their folder, when the text names the folder too: "a.mp3 and b.mp3 are in C:/work/sounds"."""
    names = [m for m in NAME.finditer(text or "") if not any(a <= m.start() < b for a, b, _ in found)]
    if not names:
        return []
    places = [os.path.dirname(p) for _, _, p in found]
    for m in START.finditer(text):
        path = re.split(r"[\s<>|*?\"'`,;()]", text[m.start():m.start() + 400], maxsplit=1)[0].rstrip(".:/\\")
        places.append(path if os.path.isdir(path) else os.path.dirname(path))
    places = [p for p in dict.fromkeys(places) if len(p) > 3]
    places += [os.path.dirname(p) for p in places if len(os.path.dirname(p)) > 3]  # REVIEW/a.mp4, next to the place that was named
    out = []
    for m in names[:20]:
        path = next((f"{p}/{m[1]}" for p in places if os.path.isfile(f"{p}/{m[1]}") and SAFE(f"{p}/{m[1]}")), None)
        if path:
            out.append((m.start(), m.end(), path.replace("\\", "/")))
    return out


def without(text):
    """The text with only the names of such files. A line with nothing but a file disappears, because the file itself is shown."""
    out, at = [], 0
    for a, b, path in mentions(text):
        before = text[at:a]
        out.append(re.sub(r"file:/{2,3}$", "", before) + os.path.basename(path))
        at = b
    if not out:
        return text
    names = {os.path.basename(p) for _, _, p in mentions(text)}
    lines = ("".join(out) + text[at:]).split("\n")
    return "\n".join(l for l in lines if l.strip(" -*`") not in names).strip()


class Show:
    LOOK = 20  # seconds before the same text is searched again: a file can appear later, or be made again

    def __init__(self, folder, say=lambda text: None):
        self.folder, self.say = folder, say
        self.known, self.busy, self.failed, self.lock = {}, set(), {}, threading.Lock()
        self.jobs = {"small": queue.Queue(), "full": queue.Queue(), "ahead": queue.Queue()}
        self.running, self.planned = {}, set()
        os.makedirs(folder, exist_ok=True)
        self.tidy(True)
        for name, jobs in self.jobs.items():  # apart, so that a long video never holds up the little pictures, and nothing holds up what was tapped
            threading.Thread(target=self.work, args=(jobs, LOW if name == "ahead" else NORMAL), daemon=True).start()

    def tidy(self, starting=False):
        """Only ever removes the small versions made here; they are made again when needed."""
        room = ROOM
        for p in sorted(glob.glob(os.path.join(glob.escape(self.folder), "*")), key=os.path.getmtime, reverse=True):
            if p.endswith(".part") and not starting:
                continue
            room -= os.path.getsize(p)
            if p.endswith(".part") or room < 0 or time.time() - os.path.getmtime(p) > KEEP:
                try:
                    os.remove(p)
                except OSError:
                    pass  # being read right now; next time

    # ---- which files a call shows
    def files(self, call):
        """[{key, name, kind, where, path}] and the texts to show, for one call."""
        stamp, now = (call["message"], call["result"]), time.time()
        old = self.known.get(call["id"])
        if old and old[0] == stamp and now - old[1] < self.LOOK:
            return old[2], old[3]
        files, texts = [], {}
        for where in ("message", "result"):
            text = call[where]
            texts[where] = without(text) if text else text
            for _, _, path in mentions(text):
                s = os.stat(path)
                key = hashlib.sha256(f"{path.lower()}|{s.st_mtime_ns}|{s.st_size}".encode()).hexdigest()[:16]
                if not any(f["key"] == key and f["where"] == where for f in files):
                    files.append({"key": key, "name": os.path.basename(path), "kind": KINDS[path.rsplit(".", 1)[1].lower()], "where": where, "path": path})
        self.known[call["id"]] = (stamp, now, files, texts)
        if now - max(call["created"], call["finished"] or 0) < AHEAD:
            for f in files:
                if f["key"] not in self.planned:
                    self.planned.add(f["key"])
                    self.jobs["ahead"].put((f, "full", self.path(f, "full")))
        return files, texts

    def view(self, call):
        """For the app: what to add to a call. The places on the PC stay here."""
        files, texts = self.files(call)
        return {**{w: t for w, t in texts.items() if t is not None}, "files": [{k: f[k] for k in ("key", "name", "kind", "where")} for f in files[:12]]} if files else {}

    def find(self, call, key):
        f = next((f for f in self.files(call)[0] if f["key"] == key), None)
        if not f:
            raise CallError("that file is no longer there, or it was changed")
        return f

    # ---- making the small versions
    def path(self, f, size):
        return os.path.join(self.folder, f"{f['key']}-{size}.{'webp' if size == 'small' else TYPE[f['kind']][0]}")

    def made(self, f, size):
        """The path of the finished version, or None while it is being made."""
        path = self.path(f, size)
        if os.path.exists(path):
            return path
        if (f["key"], size) in self.failed:
            why, at = self.failed[f["key"], size]
            if time.time() - at < 60:
                raise CallError(why)
            del self.failed[f["key"], size]
        with self.lock:
            if (f["key"], size) not in self.busy:
                self.busy.add((f["key"], size))
                self.jobs[size].put((f, size, path))
            else:
                self.hurry((f["key"], size))
        return None

    def hurry(self, what):
        """It is being made ahead, slowly, and now somebody waits for it."""
        p = self.running.get(what)
        if p and os.name == "nt":
            ctypes.windll.kernel32.SetPriorityClass(int(p._handle), NORMAL)

    def work(self, jobs, priority):
        while True:
            f, size, path = jobs.get()
            if priority == LOW:
                with self.lock:
                    if os.path.exists(path) or (f["key"], size) in self.busy:
                        continue
                    self.busy.add((f["key"], size))
            try:
                self.make(f, size, path, priority)
            except Exception as e:
                self.failed[f["key"], size] = (str(e) if isinstance(e, CallError) else "this file could not be prepared for the phone", time.time())
                self.say(f"showing a file: {type(e).__name__}")  # never its name
            finally:
                self.busy.discard((f["key"], size))

    @staticmethod
    def tool(name):
        found = shutil.which(name) or next(iter(glob.glob(os.path.expandvars(rf"%LOCALAPPDATA%\Microsoft\WinGet\Packages\*FFmpeg*\*\bin\{name}.exe"))), None)
        if not found:
            raise CallError("your PC needs the free program ffmpeg to show pictures and videos here")
        return found

    def run(self, args, limit, priority=NORMAL, what=None):
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=HIDDEN | priority if os.name == "nt" else 0)
        self.running[what] = p
        try:
            return p.communicate(timeout=limit)[0], p.returncode
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise
        finally:
            self.running.pop(what, None)

    def length(self, path):
        r = self.run([self.tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format=duration", "-of", "csv=p=0", path], 30)
        try:
            return float(r[0].decode().strip())
        except ValueError:
            return 0.0

    def make(self, f, size, path, priority=NORMAL):
        base = [self.tool("ffmpeg"), "-y", "-v", "error", "-protocol_whitelist", "file"]
        fit = lambda n: f"scale='min({n},iw)':'min({n},ih)':force_original_aspect_ratio=decrease"
        part, limit = path + ".part", 180
        if f["kind"] != "sound" and (size == "small" or f["kind"] == "image"):
            begin = ["-ss", f"{min(self.length(f['path']) / 3, 3):.2f}"] if f["kind"] == "video" else []
            args = [*base, *begin, "-i", f["path"], "-frames:v", "1", "-vf", fit(480 if size == "small" else 1800), "-c:v", "libwebp", "-quality", "70" if size == "small" else "84", "-f", "webp", part]
        elif f["kind"] == "sound":
            args = [*base, "-i", f["path"], "-vn", "-c:a", "aac", "-b:a", "96k", "-fs", str(FULL), "-movflags", "+faststart", "-f", "mp4", part]
        else:
            seconds = self.length(f["path"])
            if seconds > 1800:
                raise CallError("this video is longer than 30 minutes; watch it on your PC")
            rate = int(min(1100, max(80, FULL * 8 / 1000 / max(seconds, 1) - 80)))
            limit = 1800
            args = [*base, "-i", f["path"], "-vf", fit(1280 if rate > 500 else 640) + ",scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                    "-maxrate", f"{rate}k", "-bufsize", f"{2 * rate}k", "-r", "30", "-c:a", "aac", "-b:a", "80k", "-threads", "4", "-movflags", "+faststart", "-f", "mp4", part]
        _, bad = self.run(args, limit, priority, (f["key"], size))
        if bad or not os.path.exists(part) or not os.path.getsize(part):
            raise ValueError("ffmpeg failed")
        os.replace(part, path)
        self.tidy()

    # ---- what a device of the owner can ask for
    def small(self, wanted):
        """Little pictures, several at once: text when ready, None while being made, False if there will be none."""
        out = {}
        for call, key in wanted[:12]:
            try:
                path = self.made(self.find(call, key), "small")
                out[key] = path and self.read(path, 0, 200_000)
            except CallError:
                out[key] = False
        return out

    def full(self, call, key, part=0):
        f = self.find(call, key)
        path = self.made(f, "full")
        if not path:
            return {"wait": True}
        size, part = os.path.getsize(path), int(part)
        parts = max(1, -(-size // PART))
        if not 0 <= part < parts:
            raise CallError("there is no such part")
        return {"parts": parts, "type": TYPE[f["kind"]][1], "data": self.read(path, part * PART, PART)}

    def pieces(self, call, key, part=0, count=8):
        """For a phone: what it is, and then up to `count` pieces one after another, or only {"wait": True}."""
        f = self.find(call, key)
        path = self.made(f, "full")
        if not path:
            return {"wait": True}, []
        parts, part = max(1, -(-os.path.getsize(path) // PIECE)), int(part)
        if not 0 <= part < parts:
            raise CallError("there is no such part")

        def read(n):
            with open(path, "rb") as file:
                file.seek(n * PIECE)
                return file.read(PIECE)
        return {"parts": parts, "type": TYPE[f["kind"]][1]}, ((n, read(n)) for n in range(part, min(parts, part + max(1, min(12, int(count))))))

    @staticmethod
    def read(path, start, count):
        with open(path, "rb") as f:
            f.seek(start)
            return base64.b64encode(f.read(count)).decode()
