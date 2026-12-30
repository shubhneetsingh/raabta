"""Notes which files changed in each project folder while AIs worked on it. Standard library only, no AI."""
import json
import os
import threading
import time

from core import OWNER, app_of

INTERVAL = 180  # seconds: scan a project at most once every 3 minutes
BIG_AGAIN = 6 * 3600  # seconds: a folder that is too big is not searched again and again
KEEP_DAYS = 30  # days: remove change rows older than this
MAX_FILES = 20_000  # stop scanning if a folder has more files than this
MAX_SECONDS = 5.0  # stop scanning if walking the folder takes longer than this
MAX_BATCH = 500  # keep at most this many changed files from one scan, and note how many more

SKIP_DIRS = frozenset({
    "node_modules", ".git", "__pycache__", "dist", "build", ".next",
    ".venv", "venv", ".cache", ".wrangler", ".claude", "target", "coverage",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".turbo", ".nuxt", ".svelte-kit",
    ".parcel-cache", ".idea", ".hg", ".svn",
})
SKIP_EXTS = (
    ".log", ".db", ".db-wal", ".db-shm", ".db-journal",
    ".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm",
    ".wal", ".shm", ".journal", ".tmp", ".temp", ".swp", ".swo", ".bak",
    ".lock", ".lck", ".pid", ".key", ".pem", ".p12", ".pfx",
)
SKIP_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})

# Replaceable in tests so home-folder refusal can be verified cleanly
HOME = None


def _is_link(entry):
    try:
        if entry.is_symlink():
            return True
        if hasattr(entry, "is_junction") and entry.is_junction():
            return True
        if hasattr(os.path, "isjunction") and os.path.isjunction(entry.path):
            return True
    except OSError:
        return True
    return False


def _skip_file(name):
    low = name.lower()
    if low in SKIP_NAMES or low == ".env" or low.startswith((".env.", "~$")):
        return True
    if ".log." in low:
        return True
    return low.endswith(SKIP_EXTS)


def _norm_folder(path):
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def safe_folder(folder):
    """Whether a project folder is safe to scan: existing local directory, not network/drive root/home/link."""
    if not isinstance(folder, str) or not folder.strip():
        return False
    raw = folder.strip()
    if raw.startswith(("\\\\", "//")):
        return False
    try:
        if os.path.islink(raw) or (hasattr(os.path, "isjunction") and os.path.isjunction(raw)):
            return False
        if not os.path.isdir(raw):
            return False
        norm = _norm_folder(raw)
        if norm.startswith("\\\\"):
            return False
        if os.path.dirname(norm) == norm:  # whole drive root such as C:\ or /
            return False
        home = _norm_folder(HOME if HOME is not None else os.path.expanduser("~"))
        if norm == home:
            return False
    except OSError:
        return False
    return True


def scan(folder, max_files=MAX_FILES, max_seconds=MAX_SECONDS, clock=time.monotonic):
    """Return {rel_path: (mtime, size)} using os.scandir without opening files or following links, or None if too big."""
    if not safe_folder(folder):
        return None
    deadline = clock() + max_seconds
    found = {}
    stack = [(folder, "")]
    while stack:
        if clock() > deadline:
            return None
        cur, prefix = stack.pop()
        try:
            it = os.scandir(cur)
        except OSError:
            continue
        with it:
            for entry in it:
                if clock() > deadline:
                    return None
                if _is_link(entry):
                    continue
                name = entry.name
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    if name.lower() not in SKIP_DIRS:
                        stack.append((entry.path, f"{prefix}/{name}" if prefix else name))
                    continue
                if _skip_file(name):
                    continue
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                found[rel] = (st.st_mtime, st.st_size)
                if len(found) > max_files:
                    return None
    return found


def differ(old, new):
    """Sorted list of (path, kind) with kind in ('new', 'changed', 'gone')."""
    out = []
    for p, val in new.items():
        if p not in old:
            out.append((p, "new"))
        else:
            prev = old[p]
            if float(prev[0]) != float(val[0]) or int(prev[1]) != int(val[1]):
                out.append((p, "changed"))
    for p in old:
        if p not in new:
            out.append((p, "gone"))
    out.sort(key=lambda item: item[0])
    return out


def _day_bounds(ts):
    y, m, d = time.localtime(ts)[:3]
    start = time.mktime((y, m, d, 0, 0, 0, 0, 0, -1))
    end = time.mktime((y, m, d + 1, 0, 0, 0, 0, 0, -1))
    return start, end


class Changes:
    def __init__(self, log, say=lambda text: None, scanner=scan):
        self.log, self.say, self.scanner, self.one = log, say, scanner, threading.Lock()
        with log.lock:
            log.db.executescript("""
                create table if not exists change_scans (
                    work integer primary key, folder text, at real, files text, big integer default 0
                );
                create table if not exists changes (
                    work integer, path text, kind text, first real, last real, who text
                );
                create table if not exists change_more (
                    work integer, at real, count integer
                );
                create index if not exists changes_work_last on changes (work, last);
                create index if not exists changes_work_path on changes (work, path, last);
            """)

    def _local_ai(self, address):
        if not address or address == OWNER:
            return None
        app = app_of(address)
        if self.log.cfg["agents"].get(app, {}).get("connector") == "relay":
            return None
        return app

    def step(self, now=None, only=None):
        """One scan at a time, or two of them would compare with the same old list."""
        with self.one:
            return self._step(now, only)

    def _step(self, now, only):
        """Scan active projects whose calls were open or ended since their last scan, outside log.lock. With only, that project, now."""
        log = self.log
        now = log.now() if now is None else float(now)
        cutoff = now - KEEP_DAYS * 86400

        # 1. Decide which projects need a scan (under log.lock, cheap)
        with log.lock:
            log.db.execute("delete from changes where last<?", (cutoff,))
            log.db.execute("delete from change_more where at<?", (cutoff,))
            works = log.works.all() if log.works else []
            scans = {r["work"]: r for r in log._all("select * from change_scans")}

            eligible = []
            for w in works:
                if w["hidden"] or only not in (None, w["id"]) or not safe_folder(w.get("folder") or ""):
                    continue
                prev = scans.get(w["id"])
                if prev and now - prev["at"] < (BIG_AGAIN if prev["big"] else 0 if only else INTERVAL):
                    continue
                eligible.append((w, prev))
            if not eligible:
                return 0

            # Read open or recently finished calls once, and resolve their project cheaply with works snapshot
            min_at = min((prev["at"] for _, prev in eligible if prev), default=0.0)
            if any(prev is None for _, prev in eligible):
                min_at = 0.0
            calls = log._all(
                "select id, kind, sender, receiver, message, state, created, finished, work "
                "from calls where kind<>'stop' and receiver<>? "
                "and (state in ('ringing','answered') or (finished is not null and finished>?))",
                OWNER, min_at,
            )
            by_work = {}
            for c in calls:
                wid = log.works.of(c, works) if log.works else (c["work"] or None)
                if wid is not None:
                    by_work.setdefault(wid, []).append(c)

            todo = []
            for w, prev in eligible:
                last_at = prev["at"] if prev else 0.0
                active_calls = [
                    c for c in by_work.get(w["id"], ())
                    if c["state"] in ("ringing", "answered") or (c["finished"] is not None and c["finished"] > last_at)
                ]
                if not active_calls and not only:
                    continue
                # Only attribute who when exactly one local AI actually worked (answered or finished) since last scan
                workers = {
                    ai for c in active_calls
                    if (c["state"] == "answered" or (c["finished"] is not None and c["finished"] > last_at and c["state"] != "missed"))
                    and (ai := self._local_ai(c["receiver"])) is not None
                }
                who = next(iter(workers)) if len(workers) == 1 else ""
                norm = _norm_folder(w["folder"])
                same_dir = prev is not None and prev["folder"] == norm and not prev["big"] and prev["files"] is not None
                prev_files = json.loads(prev["files"]) if same_dir else None
                todo.append((w["id"], norm, w["folder"], prev_files, who))

        if not todo:
            return 0

        # 2. Scan unique folders OUTSIDE log.lock so calls are never held up
        scanned = {}
        for _, norm, folder, _, _ in todo:
            if norm not in scanned:
                scanned[norm] = self.scanner(folder)

        # 3. Store diffs and updated snapshots under log.lock
        day_start, day_end = _day_bounds(now)
        done = 0
        with log.lock:
            started = not log.db.in_transaction
            if started:
                log.db.execute("begin")
            try:
                for wid, norm, _, prev_files, who in todo:
                    new_files = scanned[norm]
                    done += 1
                    if new_files is None:
                        log.db.execute(
                            "insert or replace into change_scans (work, folder, at, files, big) values (?,?,?,?,1)",
                            (wid, norm, now, None),
                        )
                        continue
                    if prev_files is not None:
                        diffs = differ(prev_files, new_files)
                        kept = diffs[:MAX_BATCH]
                        extra = max(0, len(diffs) - MAX_BATCH)
                        if extra:
                            log.db.execute("insert into change_more (work, at, count) values (?,?,?)", (wid, now, extra))
                        for path, kind in kept:
                            self._record(wid, path, kind, now, who, day_start, day_end)
                    log.db.execute(
                        "insert or replace into change_scans (work, folder, at, files, big) values (?,?,?,?,0)",
                        (wid, norm, now, json.dumps(new_files)),
                    )
                if started:
                    log.db.execute("commit")
            except Exception:
                if started:
                    log.db.execute("rollback")
                raise
        return done

    def _record(self, wid, path, kind, now, who, day_start, day_end):
        db = self.log.db
        existing = db.execute(
            "select rowid, kind, who from changes where work=? and path=? and last>=? and last<? order by last desc limit 1",
            (wid, path, day_start, day_end),
        ).fetchone()
        if not existing:
            db.execute(
                "insert into changes (work, path, kind, first, last, who) values (?,?,?,?,?,?)",
                (wid, path, kind, now, now, who),
            )
            return
        old_kind, old_who = existing["kind"], existing["who"]
        if old_kind == "new" and kind == "gone":
            db.execute("delete from changes where rowid=?", (existing["rowid"],))
            return
        if old_kind == "new" and kind == "changed":
            merged_kind = "new"
        elif old_kind == "gone" and kind == "new":
            merged_kind = "changed"
        else:
            merged_kind = kind
        merged_who = old_who if old_who == who else ""
        db.execute(
            "update changes set kind=?, last=?, who=? where rowid=?",
            (merged_kind, now, merged_who, existing["rowid"]),
        )

    def view(self, work, since, until, limit=200):
        """Changed files for one project in [since, until), newest first."""
        wid, limit = int(work), max(0, int(limit))
        with self.log.lock:
            rows = self.log._all(
                "select path, kind, last as at, who from changes where work=? and last>=? and last<? order by last desc, path asc",
                wid, since, until,
            )
            extra = self.log._all(
                "select coalesce(sum(count), 0) as n from change_more where work=? and at>=? and at<?",
                wid, since, until,
            )[0]["n"]
            scan_row = self.log._all("select big from change_scans where work=?", wid)
        shown = rows[:limit]
        more = max(0, len(rows) - len(shown)) + int(extra or 0)
        return {"files": shown, "more": more, "big": bool(scan_row and scan_row[0]["big"])}

    def count(self, since, until):
        """Number of changed files per project in [since, until), in one query."""
        rows = self.log._all(
            "select work, sum(n) as n from ("
            "select work, count(*) as n from changes where last>=? and last<? group by work "
            "union all "
            "select work, count as n from change_more where at>=? and at<?"
            ") group by work",
            since, until, since, until,
        )
        return {r["work"]: r["n"] for r in rows if r["n"]}
