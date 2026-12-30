"""Schedule times in plain English and Hinglish, using this PC's local time. Pure functions, stdlib only. No AI."""
import datetime as dt
import re

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

WEEKDAYS = {
    "monday": 0, "mon": 0, "mondays": 0, "somvar": 0, "somwar": 0, "somvaar": 0, "सोमवार": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "tuesdays": 1, "mangalvar": 1, "mangalwar": 1, "mangalvaar": 1, "मंगलवार": 1,
    "wednesday": 2, "wed": 2, "wednesdays": 2, "budhvar": 2, "budhwar": 2, "budhvaar": 2, "बुधवार": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "thursdays": 3, "guruvar": 3, "guruwar": 3, "guruvaar": 3, "brihaspativar": 3, "veervar": 3, "virvar": 3, "गुरुवार": 3,
    "friday": 4, "fri": 4, "fridays": 4, "shukravar": 4, "shukrawar": 4, "shukravaar": 4, "शुक्रवार": 4,
    "saturday": 5, "sat": 5, "saturdays": 5, "shanivar": 5, "shaniwar": 5, "shanivaar": 5, "शनिवार": 5,
    "sunday": 6, "sun": 6, "sundays": 6, "ravivar": 6, "raviwar": 6, "ravivaar": 6, "itvar": 6, "itwar": 6, "etwar": 6, "रविवार": 6,
}

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
    "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9, "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}

PERIODS = {
    "subah": "morning", "savere": "morning", "morning": "morning", "सुबह": "morning",
    "dopahar": "afternoon", "afternoon": "afternoon", "noon": "afternoon", "दोपहर": "afternoon",
    "sham": "evening", "shaam": "evening", "evening": "evening", "शाम": "evening",
    "raat": "night", "rat": "night", "night": "night", "रात": "night",
}

TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
MIN_MINUTES, MAX_MINUTES = 15, 1440

# Optional timezone override for DST unit tests; None uses this PC's real local timezone.
TZ = None


def _from_ts(ts):
    return dt.datetime.fromtimestamp(ts, tz=TZ) if TZ is not None else dt.datetime.fromtimestamp(ts)


def _local_ts(day_date, hour, minute):
    """Epoch seconds for a local wall-clock date and HH:MM, handling DST fall-back and spring-forward."""
    naive = dt.datetime(day_date.year, day_date.month, day_date.day, hour, minute)
    if TZ is not None:
        aware = naive.replace(tzinfo=TZ, fold=0)
        ts = aware.timestamp()
        rt = dt.datetime.fromtimestamp(ts, tz=TZ)
        # If local clock jumped backward on a gap (unusual tzinfo), advance past the gap
        if (rt.year, rt.month, rt.day, rt.hour, rt.minute) < (day_date.year, day_date.month, day_date.day, hour, minute):
            diff = naive - rt.replace(tzinfo=None)
            ts = (naive + diff).replace(tzinfo=TZ, fold=0).timestamp()
        return ts
    ts = naive.replace(fold=0).timestamp()
    rt = dt.datetime.fromtimestamp(ts)
    if (rt.year, rt.month, rt.day, rt.hour, rt.minute) < (day_date.year, day_date.month, day_date.day, hour, minute):
        diff = naive - rt
        ts = (naive + diff).replace(fold=0).timestamp()
    return ts


def _clean_time(text):
    if not isinstance(text, str):
        raise ValueError("Write the time like 09:00 or 18:30.")
    m = TIME_RE.match(text.strip())
    if not m:
        raise ValueError("Write the time like 09:00 or 18:30.")
    h, mn = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mn <= 59):
        raise ValueError("Use a real clock time from 00:00 to 23:59.")
    return f"{h:02d}:{mn:02d}"


def _clean_date(text):
    if not isinstance(text, str):
        raise ValueError("Write the date like 2026-12-31.")
    m = DATE_RE.match(text.strip())
    if not m:
        raise ValueError("Write the date like 2026-12-31.")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        parsed = dt.date(y, mo, d)
    except ValueError:
        raise ValueError("That is not a real calendar date, write something like 2026-12-31.") from None
    return parsed.isoformat()


def valid(rule):
    """Validate and normalize a schedule rule dict, or raise ValueError with a short friendly sentence."""
    if not isinstance(rule, dict):
        raise ValueError("Choose when this should run, such as every day at 09:00.")
    every = rule.get("every")
    if every == "once":
        return {"every": "once", "date": _clean_date(rule.get("date")), "at": _clean_time(rule.get("at"))}
    if every in ("day", "weekdays"):
        return {"every": every, "at": _clean_time(rule.get("at"))}
    if every == "week":
        day = rule.get("day")
        if isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6:
            raise ValueError("Pick a weekday from Monday (0) to Sunday (6).")
        return {"every": "week", "day": day, "at": _clean_time(rule.get("at"))}
    if every == "minutes":
        n = rule.get("n")
        if isinstance(n, bool) or not isinstance(n, int):
            raise ValueError("Give a whole number of minutes, from 15 to 1440.")
        if not MIN_MINUTES <= n <= MAX_MINUTES:
            raise ValueError("Repeat interval must be between 15 minutes and 24 hours (1440 minutes).")
        return {"every": "minutes", "n": n}
    raise ValueError("Choose once, every day, weekdays, every week, or every 15 to 1440 minutes.")


def following(rule, after):
    """Next run time as epoch seconds strictly greater than after, or None when a once rule has passed."""
    r = valid(rule)
    if r["every"] == "minutes":
        return float(after) + r["n"] * 60
    h, m = map(int, r["at"].split(":"))
    if r["every"] == "once":
        y, mo, d = map(int, r["date"].split("-"))
        ts = _local_ts(dt.date(y, mo, d), h, m)
        return ts if ts > after else None
    cur = _from_ts(after).date()
    # Start one day earlier in case of rare timezone/fold edge, then walk forward up to 10 days
    for offset in range(-1, 10):
        cand = cur + dt.timedelta(days=offset)
        if r["every"] == "weekdays" and cand.weekday() >= 5:
            continue
        if r["every"] == "week" and cand.weekday() != r["day"]:
            continue
        ts = _local_ts(cand, h, m)
        if ts > after:
            return ts
    return None


def say(rule):
    """Describe a rule in plain words."""
    r = valid(rule)
    if r["every"] == "day":
        return f"Every day at {r['at']}"
    if r["every"] == "weekdays":
        return f"Weekdays at {r['at']}"
    if r["every"] == "week":
        return f"Every {DAY_NAMES[r['day']]} at {r['at']}"
    if r["every"] == "once":
        y, mo, d = map(int, r["date"].split("-"))
        return f"{d} {MONTH_NAMES[mo - 1]} at {r['at']}"
    n = r["n"]
    if n % 60 == 0:
        h = n // 60
        return "Every hour" if h == 1 else f"Every {h} hours"
    return f"Every {n} minutes"


# ---- Natural-language parsing (English + Hinglish)
def _parse_clock(text):
    """Extract a single unambiguous clock time from text, returning ('HH:MM', remaining_text)."""
    s = " " + text + " "
    period = None
    for word, kind in PERIODS.items():
        m = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", s, re.I)
        if m:
            if period and period != kind:
                raise ValueError("Use only one time of day, like 09:00 or 9 am.")
            period = kind
            s = s[:m.start()] + " " + s[m.end():]

    # Look for HH:MM am/pm, H am/pm, HH:MM, or H baje / bare H (avoid matching inside years like 2026 or ordinals like 31st)
    pat = re.compile(
        r"(?<!\w)(?:at\s+)?(\d{1,2})(?::(\d{2}))?(?:\s*(?:(a\.?m\.?|p\.?m\.?)(?!\w)|(baje|बजे)(?![\w\u0900-\u0963\u0966-\u097f]))|(?![A-Za-z0-9]))",
        re.I,
    )
    matches = []
    for m in pat.finditer(s):
        # Skip ISO dates (2026-12-31) or numbers that belong to a calendar date (31 December)
        before = s[:m.start()].rstrip()
        after = s[m.end():].lstrip()
        if m.group(2) is None and m.group(3) is None and m.group(4) is None:
            if before.endswith("-") or after.startswith("-"):
                continue
            next_word = after.split(" ", 1)[0].lower() if after else ""
            prev_word = before.rsplit(" ", 1)[-1].lower() if before else ""
            if next_word in MONTHS or prev_word in MONTHS:
                continue
        matches.append(m)

    if not matches:
        raise ValueError("Please include a time, such as 09:00, or 9 am.")
    if len(matches) > 1:
        raise ValueError("Give only one time, such as every day 09:00 or tomorrow at 9 am.")

    m = matches[0]
    h = int(m.group(1))
    mn = int(m.group(2)) if m.group(2) is not None else 0
    ampm = m.group(3).replace(".", "").lower() if m.group(3) else None
    has_colon = m.group(2) is not None

    if mn > 59:
        raise ValueError("Use minutes from 00 to 59, like 09:30.")
    if ampm:
        if not 1 <= h <= 12:
            raise ValueError("With am or pm use an hour from 1 to 12, like 9 am.")
        if period == "morning" and ampm == "pm" or period in ("evening", "night") and ampm == "am":
            raise ValueError("That morning/evening word does not match am/pm; write something like 09:00 or 9 am.")
        h = 0 if (ampm == "am" and h == 12) else (h + 12 if (ampm == "pm" and h != 12) else h)
    elif period:
        if h > 23:
            raise ValueError("Use a real hour, such as 9 am or 6 pm.")
        if period == "morning":
            if h == 12 or h > 12:
                raise ValueError("With morning use 1 to 11, like morning 9 or 9 am.")
        elif period == "afternoon":
            if 1 <= h <= 5:
                h += 12
            elif not 12 <= h <= 17:
                raise ValueError("With afternoon use 12 to 5, like afternoon 2 or 2 pm.")
        elif period == "evening":
            if 1 <= h <= 11:
                h += 12
            elif not 12 <= h <= 23:
                raise ValueError("With evening use 4 to 11, like evening 6 or 6 pm.")
        elif period == "night":
            if h == 12:
                h = 0
            elif 6 <= h <= 11:
                h += 12
            elif not (0 <= h <= 4 or 18 <= h <= 23):
                raise ValueError("With night say a time like night 9 or 21:00.")
    elif has_colon:
        if not 0 <= h <= 23:
            raise ValueError("Use a real 24-hour time from 00:00 to 23:59.")
    else:
        # Bare hour without :MM, am/pm, or subah/sham/raat: only 0 or 13..23 is unambiguous
        if 13 <= h <= 23 or h == 0:
            pass
        elif 1 <= h <= 12:
            raise ValueError("Please say morning or evening, such as 9 am or 9 pm.")
        else:
            raise ValueError("Use a real time like 09:00 or 9 am.")

    rest = (s[:m.start()] + " " + s[m.end():]).strip()
    rest = re.sub(r"\s+", " ", rest)
    return f"{h:02d}:{mn:02d}", rest


def _parse_relative(s, now):
    """Handle 'in 2 hours', 'in 30 minutes', '30 minute baad', '2 ghante mein'."""
    m = re.fullmatch(
        r"(?:in\s+)(\d+)\s*(hours?|hrs?|h|minutes?|mins?|m)(?:\s+(?:and\s+)?(\d+)\s*(minutes?|mins?|m))?",
        s,
        re.I,
    )
    if not m:
        m = re.fullmatch(r"(\d+)\s*(ghante|ghanta|hours?|hrs?|minutes?|mins?|min)\s+(?:baad|bad|mein|me)", s, re.I)
    if not m:
        return None
    n1, u1 = int(m.group(1)), m.group(2).lower()
    mins = n1 * 60 if u1.startswith(("h", "g")) else n1
    if m.lastindex and m.lastindex >= 3 and m.group(3):
        if not u1.startswith(("h", "g")):
            raise ValueError("Write a relative time like in 2 hours or in 30 minutes.")
        mins += int(m.group(3))
    if mins <= 0:
        raise ValueError("Pick a time in the future, like in 30 minutes or in 2 hours.")
    target = _from_ts(now) + dt.timedelta(minutes=mins)
    if _local_ts(target.date(), target.hour, target.minute) <= now:
        target += dt.timedelta(minutes=1)
    return {"every": "once", "date": target.date().isoformat(), "at": f"{target.hour:02d}:{target.minute:02d}"}


def _parse_interval(s):
    """Handle 'every 30 minutes', 'every 2 hours', 'har 30 minute', 'hourly'."""
    if re.fullmatch(r"(?:hourly|every\s+hour|har\s+ghante)", s, re.I):
        return valid({"every": "minutes", "n": 60})
    m = re.fullmatch(
        r"(?:every|har)\s+(\d+)\s*(minutes?|mins?|min|m|hours?|hrs?|hr|h|ghante|ghanta)",
        s,
        re.I,
    )
    if not m:
        return None
    val, unit = int(m.group(1)), m.group(2).lower()
    n = val * 60 if unit.startswith(("h", "g")) else val
    return valid({"every": "minutes", "n": n})


def _parse_named_date(rest, at_str, now):
    """Handle ISO dates and '31 December' / 'December 31' (with optional year)."""
    h, mn = map(int, at_str.split(":"))
    today = _from_ts(now).date()

    # ISO YYYY-MM-DD
    m = re.fullmatch(r"(?:on\s+)?(\d{4})-(\d{1,2})-(\d{1,2})", rest, re.I)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            chosen = dt.date(y, mo, d)
        except ValueError:
            raise ValueError("That is not a real calendar date, write something like 2026-12-31 18:00.") from None
        if _local_ts(chosen, h, mn) <= now:
            raise ValueError("That date and time is in the past. Pick a future date and time.")
        return {"every": "once", "date": chosen.isoformat(), "at": at_str}

    # "31 December [2026]" or "December 31 [2026]"
    m1 = re.fullmatch(r"(?:on\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)(?:\s+(\d{4}))?", rest, re.I)
    m2 = re.fullmatch(r"(?:on\s+)?([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?", rest, re.I)
    mo = d = y = None
    if m1 and m1.group(2).lower() in MONTHS:
        d, mo, y = int(m1.group(1)), MONTHS[m1.group(2).lower()], int(m1.group(3)) if m1.group(3) else None
    elif m2 and m2.group(1).lower() in MONTHS:
        mo, d, y = MONTHS[m2.group(1).lower()], int(m2.group(2)), int(m2.group(3)) if m2.group(3) else None
    else:
        return None

    if y is not None:
        try:
            chosen = dt.date(y, mo, d)
        except ValueError:
            raise ValueError("That is not a real calendar date, write something like 31 December 18:00.") from None
        if _local_ts(chosen, h, mn) <= now:
            raise ValueError("That date and time is in the past. Pick a future date and time.")
        return {"every": "once", "date": chosen.isoformat(), "at": at_str}

    # No year given: use this year if date >= today, otherwise next year
    year = today.year
    try:
        chosen = dt.date(year, mo, d)
    except ValueError:
        # Handle Feb 29 if current year is not a leap year
        if mo == 2 and d == 29:
            while True:
                year += 1
                try:
                    chosen = dt.date(year, 2, 29)
                    break
                except ValueError:
                    continue
        else:
            raise ValueError("That is not a real calendar date, write something like 31 December 18:00.") from None
    else:
        if chosen < today:
            year += 1
            try:
                chosen = dt.date(year, mo, d)
            except ValueError:
                raise ValueError("Please include the year for 29 February, like 2028-02-29 09:00.") from None

    if _local_ts(chosen, h, mn) <= now:
        raise ValueError("That time has already passed today. Pick a later time or tomorrow.")
    return {"every": "once", "date": chosen.isoformat(), "at": at_str}


def understand(text, now):
    """Turn plain English or Hinglish schedule text into a validated rule dict, or raise ValueError."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Write when to run, like every day 09:00, tomorrow 09:00, or every 30 minutes.")
    s = re.sub(r"[,]+", " ", text.strip())
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"^(?:every|each) (morning|afternoon|evening|night)(?: at)? (?=\d)", r"every day \1 ", s, flags=re.I)  # "every morning at 9"

    # 1. Relative times ('in 2 hours') and repeating intervals ('every 30 minutes')
    rel = _parse_relative(s, now)
    if rel is not None:
        return valid(rel)
    iv = _parse_interval(s)
    if iv is not None:
        return iv

    # 2. Extract exact clock time and inspect the schedule part
    at_str, rest = _parse_clock(s)
    rest = re.sub(r"\b(?:at|ko|par|pe)\b", " ", rest, flags=re.I)
    rest = re.sub(r"\s+", " ", rest).strip()
    low = rest.lower()

    if not low:
        raise ValueError("Please say which day or repeat, like today 18:00, tomorrow 09:00, or every day 09:00.")

    # Every day
    if low in ("every day", "everyday", "daily", "roz", "rozana", "har roz", "har din", "रोज", "रोजाना", "हर दिन", "हर रोज"):
        return {"every": "day", "at": at_str}

    # Weekdays
    if low in ("weekdays", "weekday", "every weekday", "mon-fri", "mon to fri", "monday to friday", "somvar se shukravar"):
        return {"every": "weekdays", "at": at_str}

    # Weekly: "every monday", "har somvar", "mondays"
    m_week = re.fullmatch(r"(?:every|har|हर)\s+(\S+)", low)
    if m_week and m_week.group(1) in WEEKDAYS:
        return {"every": "week", "day": WEEKDAYS[m_week.group(1)], "at": at_str}
    if low.endswith("s") and low in WEEKDAYS:
        return {"every": "week", "day": WEEKDAYS[low], "at": at_str}

    # One-shot today / tomorrow / day after tomorrow
    today = _from_ts(now).date()
    h, mn = map(int, at_str.split(":"))
    day_offsets = {
        "today": 0, "aaj": 0, "आज": 0,
        "tomorrow": 1, "kal": 1, "कल": 1,
        "day after tomorrow": 2, "parso": 2, "parson": 2, "परसों": 2,
    }
    if low in day_offsets:
        chosen = today + dt.timedelta(days=day_offsets[low])
        if _local_ts(chosen, h, mn) <= now:
            raise ValueError("That time has already passed. Pick a later time or tomorrow.")
        return {"every": "once", "date": chosen.isoformat(), "at": at_str}

    # Explicit date (ISO or '31 December')
    named = _parse_named_date(rest, at_str, now)
    if named is not None:
        return named

    # Bare weekday without 'every'
    if low in WEEKDAYS:
        raise ValueError(f"Say every {DAY_NAMES[WEEKDAYS[low]]} {at_str} to repeat, or give a date for once.")

    raise ValueError("Could not understand that schedule. Try every day 09:00, every Monday 09:00, tomorrow 09:00, or every 30 minutes.")
