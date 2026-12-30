"""Hides keys, tokens and passwords in messages before they are saved, indexed or sent on. No AI."""
import re

from unseen import visible

MASK = "[hidden]"

# ---- 1. Private key blocks (scanned linearly so missing END markers can never stall)
PEM_START = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----")
PEM_END = re.compile(r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----")
PEM_BODY = re.compile(r"(?:[ \t]*\r?\n[ \t]*[A-Za-z0-9+/=]{16,})+")

# ---- 2. Keys of well-known services and JWTs (distinct prefixes, linear regex)
SERVICE_KEYS = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"sk-ant-[A-Za-z0-9_-]{20,}"                          # Anthropic
    r"|sk-(?:proj|svcacct|admin|live|test)-[A-Za-z0-9_-]{20,}"  # OpenAI scoped
    r"|sk-[A-Za-z0-9]{20,}"                               # OpenAI classic
    r"|AIza[0-9A-Za-z_-]{33,42}"                          # Google API key
    r"|ya29\.[0-9A-Za-z_.-]{20,}"                         # Google OAuth access token
    r"|GOCSPX-[0-9A-Za-z_-]{20,}"                         # Google OAuth client secret
    r"|gh[pousr]_[A-Za-z0-9]{24,}"                        # GitHub tokens
    r"|github_pat_[A-Za-z0-9_]{20,}"                      # GitHub fine-grained PAT
    r"|xox[baprs]-[0-9A-Za-z-]{10,}"                      # Slack tokens
    r"|xapp-\d-[A-Za-z0-9-]{15,}"                         # Slack app token
    r"|(?:AKIA|ASIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA)[0-9A-Z]{16}"  # AWS access key ID
    r"|(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{16,}"          # Stripe secret/restricted key
    r"|whsec_[0-9A-Za-z]{20,}"                            # Stripe webhook secret
    r"|sbp_[0-9a-fA-F]{32,}"                              # Supabase CLI token
    r"|sb_secret_[A-Za-z0-9_-]{20,}"                      # Supabase secret key
    r"|nfp_[A-Za-z0-9]{20,}"                              # Netlify PAT
    r"|v1\.0-[0-9a-fA-F]{24}-[0-9a-fA-F]{40,}"            # Cloudflare origin key
    r"|cf[au]t_[A-Za-z0-9_-]{20,}"                        # Cloudflare prefixed token
    r"|\d{8,11}:AA[A-Za-z0-9_-]{28,}"                     # Telegram bot token
    r"|hf_[A-Za-z0-9]{20,}"                               # Hugging Face token
    r"|gsk_[A-Za-z0-9]{20,}"                              # Groq key
    r"|npm_[A-Za-z0-9]{24,}"                              # npm token
    r"|pypi-[A-Za-z0-9_-]{30,}"                           # PyPI token
    r"|glpat-[A-Za-z0-9_-]{20,}"                          # GitLab PAT
    r"|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"        # SendGrid key
    r"|eyJ[A-Za-z0-9_-]{6,}\.ey[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{8,}"  # JWT
    r")(?![A-Za-z0-9_-])"
)

# ---- 3. Passwords in web/database URLs and sensitive query parameters
URL_PASS = re.compile(r"(\b[a-zA-Z][a-zA-Z0-9+.-]{1,15}://[^/\s:@\"'<>]{0,120}:)([^/\s@\"'<>]+)(@)")
URL_QUERY = re.compile(
    r"([?&](?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|client[_-]?secret|secret[_-]?key|secret|token|password|passwd|pwd)=)"
    r"([^&\s#\"'<>]+)",
    re.I,
)

# ---- 4. Bearer and Basic auth headers/tokens
AUTH_BEARER = re.compile(r"(?i)(\b(?:(Authorization[ \t]*:[ \t]*)?Bearer)[ \t]+)([A-Za-z0-9._~+/=-]{6,})(?![A-Za-z0-9._~+/=-])")
AUTH_BASIC = re.compile(r"(?i)(\bAuthorization[ \t]*:[ \t]*Basic[ \t]+)([A-Za-z0-9+/]{8,}={0,2})(?![A-Za-z0-9+/=])")

# ---- 5. Labeled values in English, German, Hinglish and Hindi
PASS_LABELS = (
    r"password|passwd|passwort|pwd|passphrase|passcode"
    r"|(?:api|secret|access|private|auth|master|service|anon|openai|anthropic|gemini|google|github|slack|aws|stripe|supabase|netlify|cloudflare|cf|telegram|hf|huggingface)[\s_-]+(?:(?:secret|access|api|service|role|anon|private)[\s_-]+){0,2}key|apikey"
    r"|(?:client|app|webhook|signing|jwt|auth|api|aws|stripe|supabase|cloudflare)[\s_-]+secret|secret"
    r"|पासवर्ड|पासकोड|सीक्रेट(?:\s+की)?|एपीआई\s*की"
)
TOKEN_LABELS = (
    r"(?:access|refresh|auth|api|bot|session|csrf|bearer|github|slack|supabase|netlify|cloudflare|cf|telegram|hf|huggingface)[\s_-]+(?:api[\s_-]+)?token"
    r"|token|टोकन"
)
PIN_LABELS = r"(?:m|upi[\s_-]+|atm[\s_-]+)?pin|otp|पिन|ओटीपी"

LABEL_ALL = rf"(?:(?P<pin>{PIN_LABELS})|(?P<tok>{TOKEN_LABELS})|(?P<pwd>{PASS_LABELS}))"
# Connector BEFORE value: ":", "=", "=>", "->", or word verb "is", "ist", "hai", "है", "ye(h) hai"
SEP_BEFORE = r"""(?:[ \t]*["'`]?[ \t]*(?::|=>?|->)[ \t]*|[ \t]+(?:(?:ye|yeh)[ \t]+)?(?:ist|is|hai|है)(?:[ \t]*:[ \t]*|[ \t]+))"""
# Value: quoted string OR single non-whitespace token (bounded length so no backtracking)
VAL_Q = r"""(?P<q>["'`])(?P<qv>[^"'`\r\n]{1,120})(?P=q)"""
VAL_U = r"(?P<uv>[^\s\"'`<>]{1,120})"
DEV_WORD = r"\w\u0900-\u0963\u0966-\u097f"  # word chars + Devanagari letters/marks/digits (excluding danda ।/॥)

# Match either: label + connector + value, OR Hinglish/Hindi SOV: label + space + value + space + hai/है/aaya
LABELED = re.compile(
    rf"""(?i)(?<![{DEV_WORD}])(?P<lead>["'`]?{LABEL_ALL})(?:"""
    rf"""(?P<sep>{SEP_BEFORE})(?:{VAL_Q}|{VAL_U})"""
    rf"""|(?P<sp>[ \t]+)(?:(?P<q2>["'`])(?P<qv2>[^"'`\r\n]{{1,120}})(?P=q2)|(?P<uv2>[^\s"'`<>]{{1,120}}))(?P<tail>[ \t]+(?:hai|है|aaya|aya)(?![{DEV_WORD}]))"""
    r""")"""
)

# ---- Non-secret guards: when in doubt about a normal word, do not hide it
HEX16 = re.compile(r"^[0-9a-f]{16}$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
CHAT_ADDR = re.compile(r"^(?:claude|antigravity|muse|owner|codex|cursor):|^local_[0-9a-f-]{16,}$", re.I)
HEX_HASH = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")
FILE_EXT = re.compile(r"\.(?:py|js|ts|tsx|jsx|json|txt|md|env|key|pem|db|log|ya?ml|toml|html|css|ps1|sh|exe|bat|csv|xml|sql|png|jpe?g|webp|gif|mp4|mp3|wav|pdf)$", re.I)
PATH_START = re.compile(r"^(?:[A-Za-z]:[/\\]|/|~[/\\]|\.{1,2}[/\\]|https?://|www\.)", re.I)
VERSION_RE = re.compile(r"^v?\d+(?:\.\d+){1,3}(?:-[A-Za-z0-9.]+)?$", re.I)
DATE_TIME = re.compile(r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T ]\d{2}:\d{2}(?::\d{2})?Z?)?|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}:\d{2}(?::\d{2})?)$")
PRICE_UNIT = re.compile(r"^(?:[$₹€£]|rs\.?|usd|inr|eur)\d|\d+(?:[.,]\d+)?(?:k|m|b|kb|mb|gb|ms|s|%|px)$", re.I)
PURE_NUM = re.compile(r"^[\d,._]+$")
PIN_NUM = re.compile(r"^\d{4,8}$")
PIN_ALNUM = re.compile(r"^[A-Za-z0-9]{4,8}$")
DEVANAGARI_ONLY = re.compile(r"^[\u0900-\u097f]+$")
PLACEHOLDER = re.compile(r"^(?:your[_-].*|example.*|placeholder.*|changeme.*|redacted|hidden|masked|xxx+|test[_-]?key|dummy.*|<[^>]+>|\{[^}]+\}|\$[A-Za-z_]\w*|os\.\w+.*|process\.env.*)$", re.I)
PROSE_WORDS = frozenset({
    "none", "null", "true", "false", "wrong", "invalid", "valid", "correct", "incorrect", "expired", "missing",
    "empty", "required", "optional", "ready", "done", "sent", "changed", "updated", "reset", "hidden", "redacted",
    "masked", "saved", "stored", "loaded", "refreshed", "revoked", "rotated", "created", "deleted", "removed",
    "checked", "verified", "protected", "encrypted", "hashed", "shared", "leaked", "exposed", "needed", "asked",
    "given", "found", "used", "shown", "kept", "safe", "unsafe", "strong", "weak", "short", "long", "same",
    "different", "old", "new", "here", "there", "this", "that", "not", "no", "yes", "ok", "okay", "never",
    "always", "only", "also", "still", "already", "enabled", "disabled", "active", "inactive", "pending",
    "blocked", "allowed", "denied", "failed", "working", "broken", "fixed", "cleared", "copied", "pasted",
    "authentication", "authorization", "credentials", "header", "headers", "scheme", "format", "prefix",
    "bearer", "basic", "token", "secret", "password", "passcode", "passwd", "pin", "otp", "key", "value",
    "string", "text", "field", "input", "file", "path", "line", "code", "param", "config", "data", "error",
    "usage", "count", "limit", "length", "size", "type", "name", "mode", "state", "status", "check", "rule",
    "galat", "sahi", "theek", "nahi", "bhool", "yaad", "aaya", "bheja", "badla", "chahiye", "kharab", "band",
    "chalu", "khali", "nava", "naya", "purana", "mil", "gaya", "hua", "karo", "karna", "diya", "liya", "rakha",
})
SECRET_SYMS = set("!@#$%^&*+=~?/")


def _hide_pem(text):
    if "PRIVATE KEY" not in text:
        return text
    out, pos = [], 0
    for m in PEM_START.finditer(text):
        if m.start() < pos:
            continue
        out.append(text[pos:m.start()])
        end = PEM_END.search(text, m.end())
        if end:
            out.append(MASK)
            pos = end.end()
        else:
            body = PEM_BODY.match(text, m.end())
            if body:
                out.append(MASK)
                pos = body.end()
            else:
                out.append(text[m.start():m.end()])
                pos = m.end()
    out.append(text[pos:])
    return "".join(out)


def _trim_punct(val):
    """Split trailing sentence punctuation off an unquoted token so it stays in place."""
    keep = ""
    while val and val[-1] in ".,;)]}":
        if val[-1] == ")" and "(" in val:
            break
        if val[-1] == "]" and "[" in val:
            break
        if val[-1] == "}" and "{" in val:
            break
        keep = val[-1] + keep
        val = val[:-1]
    return val, keep


def _is_non_secret(val):
    if not val or MASK in val or len(val) < 4:
        return True
    low = val.lower()
    if low in PROSE_WORDS or PLACEHOLDER.match(val):
        return True
    if HEX16.match(val) or UUID_RE.match(val) or CHAT_ADDR.match(val) or HEX_HASH.match(val):
        return True
    if PATH_START.match(val) or FILE_EXT.search(val):
        return True
    if VERSION_RE.match(val) or DATE_TIME.match(val) or PRICE_UNIT.match(val):
        return True
    if "/" in val or "\\" in val:
        # Paths like a/b/c are never secrets; only base64-like tokens with digits/mixed-case and no spaces qualify
        if " " in val or not (any(c.isdigit() for c in val) and any(c.isupper() for c in val) and any(c.islower() for c in val)):
            return True
    return False


def _looks_secret(val, kind, quoted=False):
    if _is_non_secret(val):
        return False
    if kind == "pin":
        return bool(PIN_NUM.match(val) or (PIN_ALNUM.match(val) and any(c.isdigit() for c in val) and not val.lower() in PROSE_WORDS))
    if DEVANAGARI_ONLY.match(val):
        return False
    has_digit = any(c.isdigit() for c in val)
    has_upper = any(c.isupper() for c in val)
    has_lower = any(c.islower() for c in val)
    has_inner_upper = any(c.isupper() for c in val[1:])
    has_sym = any(c in SECRET_SYMS for c in val)
    if kind == "tok":
        if PURE_NUM.match(val) or len(val) < 6:
            return False
        if has_digit or has_sym or (has_lower and has_inner_upper and len(val) >= 8):
            return True
        if ("-" in val or "_" in val) and len(val) >= 12 and (has_digit or has_upper):
            return True
        return len(val) >= 20 and val.isalnum()
    # kind == "pwd" (password / passwort / pwd / secret / api key)
    if PURE_NUM.match(val):
        return bool(PIN_NUM.match(val) or (val.isdigit() and 4 <= len(val) <= 16))
    if has_digit or has_sym:
        return True
    if has_lower and has_inner_upper and len(val) >= 6:
        return True
    if quoted and " " in val and len(val) >= 8:
        words = [w.lower().strip(".,!?") for w in val.split() if w.strip(".,!?")]
        if words and not all(w in PROSE_WORDS for w in words) and any(any(c.isdigit() or c in SECRET_SYMS for c in w) for w in words):
            return True
    return len(val) >= 20 and val.isalnum()


def _mask_query(m):
    prefix, val = m.group(1), m.group(2)
    return prefix + (MASK if _looks_secret(val, "pwd") else val)


def _mask_bearer(m):
    prefix, has_auth, val = m.group(1), bool(m.group(2)), m.group(3)
    if _is_non_secret(val) or PURE_NUM.match(val):
        return m.group(0)
    if has_auth or _looks_secret(val, "tok"):
        return prefix + MASK
    return m.group(0)


def _mask_labeled(m):
    kind = "pin" if m.group("pin") else "tok" if m.group("tok") else "pwd"
    if m.group("sep") is not None:
        prefix, tail = m.group("lead") + m.group("sep"), ""
        q, raw = m.group("q") or "", m.group("qv") if m.group("q") else m.group("uv")
    else:
        prefix, tail = m.group("lead") + m.group("sp"), m.group("tail")
        q, raw = m.group("q2") or "", m.group("qv2") if m.group("q2") else m.group("uv2")
    val, keep = (raw, "") if q else _trim_punct(raw)
    # Never hide a bare all-digits value after generic "secret" (e.g. "secret: 1234" could be an ID) unless password/pin
    if kind == "pwd" and PURE_NUM.match(val) and "secret" in m.group("lead").lower() and "pass" not in m.group("lead").lower():
        return m.group(0)
    if not _looks_secret(val, kind, quoted=bool(q)):
        return m.group(0)
    return f"{prefix}{q}{MASK}{q}{keep}{tail}"


def hide(text):
    """Replace keys, tokens and passwords with [hidden], and take out what can't be seen. Everything else stays untouched."""
    if not isinstance(text, str) or not text:
        return text
    out = _hide_pem(visible(text))
    out = SERVICE_KEYS.sub(MASK, out)
    out = URL_PASS.sub(r"\1" + MASK + r"\3", out)
    out = URL_QUERY.sub(_mask_query, out)
    out = AUTH_BASIC.sub(r"\1" + MASK, out)
    out = AUTH_BEARER.sub(_mask_bearer, out)
    out = LABELED.sub(_mask_labeled, out)
    return out
