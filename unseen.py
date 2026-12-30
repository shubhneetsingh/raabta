"""Takes characters out of a text that show nothing on screen but can carry a message an AI reads and the owner can't see. No AI."""
import re

FLAG = "\U0001f3f4(?:\U000e0067\U000e0062(?:\U000e0065\U000e006e\U000e0067|\U000e0073\U000e0063\U000e0074|\U000e0077\U000e006c\U000e0073))\U000e007f"  # the flags of England, Scotland and Wales are written with them
CARRIES = re.compile(
    f"({FLAG}|[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff][\U000e0100-\U000e01ef])"  # these stay: a flag, and a special form of a Chinese or Japanese sign
    "|[\U000e0000-\U000e0fff\u202a-\u202e\u2066-\u2069]"  # invisible letters, and signs that show a text in another order than it is read
    "|([\u200b-\u200f\u2060-\u2064\ufe00-\ufe0f])[\u200b-\u200f\u2060-\u2064\ufe00-\ufe0f]{2,}")  # Hindi, Arabic and emojis need one or two of these, never a row of them
SILENT = re.compile("[\u200b\u2060-\u2064\ufeff\u00ad\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")  # comes along with text copied from a web page and means nothing


def carries(text):
    """Whether something was hidden in it. A leftover from copying doesn't count."""
    return isinstance(text, str) and any(not m[1] for m in CARRIES.finditer(text))


def visible(text):
    if not isinstance(text, str) or text.isascii() and text.isprintable():
        return text
    return SILENT.sub("", CARRIES.sub(lambda m: m[1] or m[2] or "", text))
