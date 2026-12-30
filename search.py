"""Full-text search over old calls, using SQLite FTS5 inside calls.db. Only reads and indexes calls that are there. No AI."""
import sqlite3
import unicodedata

BATCH = 50  # calls indexed per step(), so startup catches up in small batches without holding log.lock
TEXT = 240  # max characters returned in the short piece of text around a hit
MAX_WORDS = 20  # cap query terms so a long pasted message cannot blow up FTS5
MARKS = "".join(chr(c) for c in range(0x0900, 0x0980) if unicodedata.category(chr(c)) in ("Mn", "Mc")) + "\u200c\u200d"  # Devanagari vowel signs, virama, nukta, anusvara
MARK_SET = frozenset(MARKS)
FTS_SQL = f"create virtual table if not exists search_fts using fts5(message, result, tokenize=\"unicode61 tokenchars '{MARKS}'\")"


def norm(text):
    return unicodedata.normalize("NFC", str(text or ""))


def terms(words):
    """Safe word tokens from anything a person or AI types, keeping Hindi combining marks with their words."""
    out, buf = [], []
    for ch in norm(words):
        if ch.isalnum() or ch in MARK_SET:
            buf.append(ch)
        elif buf:
            out.append("".join(buf))
            buf.clear()
            if len(out) >= MAX_WORDS:
                break
    if buf and len(out) < MAX_WORDS:
        out.append("".join(buf))
    return out


def trim(text, words):
    """Short, single-line piece of text around the hit."""
    text = " ".join(str(text or "").split())
    if len(text) <= TEXT:
        return text
    low = text.lower()
    pos = min((i for w in words if (i := low.find(w.lower())) >= 0), default=0)
    start = max(0, pos - TEXT // 3)
    end = min(len(text), start + TEXT)
    start = max(0, end - TEXT)
    return ("..." if start else "") + text[start:end].strip() + ("..." if end < len(text) else "")


class Search:
    BATCH = BATCH

    def __init__(self, log):
        self.log = log
        with log.lock:
            log.db.execute(FTS_SQL)
            log.db.execute("create table if not exists search_seen (id integer primary key, result text not null)")

    def step(self):
        """Adds new calls and refreshes calls whose result changed, in small batches under log.lock."""
        db = self.log.db
        with self.log.lock:
            rows = db.execute(
                "select c.id, c.kind, c.message, coalesce(c.result, '') as result, s.id is not null as seen "
                "from calls c left join search_seen s on s.id=c.id "
                "where c.kind<>'stop' and (s.id is null or coalesce(c.result, '') <> s.result) "
                "order by c.id limit ?",
                (self.BATCH,),
            ).fetchall()
            if not rows:
                return 0
            started = not db.in_transaction
            if started:
                db.execute("begin")
            try:
                for r in rows:
                    cid, msg, res = r["id"], "" if r["kind"] == "callback" else norm(r["message"]), norm(r["result"])  # a callback repeats the call it is about
                    if r["seen"]:
                        db.execute("delete from search_fts where rowid=?", (cid,))
                    db.execute("insert into search_fts (rowid, message, result) values (?,?,?)", (cid, msg, res))
                    db.execute("insert or replace into search_seen (id, result) values (?,?)", (cid, r["result"]))
                if started:
                    db.execute("commit")
            except Exception:
                if started:
                    db.execute("rollback")
                raise
            return len(rows)

    def find(self, words, who=None, work=None, limit=20):
        """Finds matching calls, best and newest first. who=None is the owner; anyone else only sees own calls or calls of projects they belong to now."""
        picked = terms(words)
        limit = max(0, int(limit))
        if not picked or not limit:
            return []
        match = " ".join(f'"{t}"' + "*" * (len(t) > 2) for t in picked)  # the beginning of a word is enough
        want_work = None if work is None else int(work)
        with self.log.lock:
            works = self.log.works.all() if self.log.works else []
            allowed = None if who is None else {w["id"] for w in works if not w["hidden"] and who in w["members"]}
            try:
                cur = self.log.db.execute(
                    "select c.id, c.kind, c.sender, c.receiver, c.message, c.state, c.created, c.work, "
                    "snippet(search_fts, -1, '', '', '...', 24) as hit "
                    "from search_fts join calls c on c.id=search_fts.rowid "
                    "where search_fts match ? and c.kind<>'stop' "
                    "order by bm25(search_fts), c.created desc, c.id desc",
                    (match,),
                )
            except sqlite3.OperationalError:
                return []
            out = []
            try:
                for r in cur:
                    c = dict(r)
                    c_work = self.log.works.of(c, works) if self.log.works else (c["work"] or None)
                    if allowed is not None and c["sender"] != who and c["receiver"] != who and (c_work is None or c_work not in allowed):
                        continue
                    if want_work is not None and c_work != want_work:
                        continue
                    out.append({
                        "id": c["id"],
                        "when": c["created"],
                        "sender": c["sender"],
                        "receiver": c["receiver"],
                        "work": c_work,
                        "state": c["state"],
                        "text": trim(c["hit"], picked),
                    })
                    if len(out) >= limit:
                        break
            finally:
                cur.close()
            return out
