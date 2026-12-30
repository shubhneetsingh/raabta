"""Says whether a Claude chat is listening for calls: prints "listening" or "not listening". Changes nothing, uses no AI."""
import msvcrt
import os

from core import HERE

DATA = os.environ.get("SWITCHBOARD_DATA") or os.path.join(HERE, "data")


def is_listening():
    with open(os.path.join(DATA, "claude.listening"), "a") as f:  # listen.py holds this while it runs
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return False


if __name__ == "__main__":
    print("listening" if is_listening() else "not listening")
