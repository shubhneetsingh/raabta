"""Windows starts a scheduled program with low priority for the processor, the disk and the memory. On a full PC the phone line then came last:
calls waited for minutes, while the work that needed them went on. This gives it the same turn as any other program. No AI."""
import ctypes
import os


def fair():
    """True if this program now has normal priority everywhere."""
    if os.name != "nt":
        return False
    k, nt, me = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll"), ctypes.c_void_p(-1)  # -1: this program itself
    four = lambda n: ctypes.byref(ctypes.c_ulong(n))
    cpu = k.SetPriorityClass(me, 0x20)
    disk = nt.NtSetInformationProcess(me, 33, four(2), 4) == 0
    return bool(cpu and disk and k.SetProcessInformation(me, 0, four(5), 4))
