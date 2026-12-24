"""One running app per desktop session: a second launch only brings the first one's window to the front."""
import ctypes
import time
from ctypes import wintypes as wt

NAME = "Local\\MeetingAssist.show"
ERROR_ALREADY_EXISTS = 183
ASFW_ANY = 0xFFFFFFFF


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateEventW.argtypes = [wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR]
    k.CreateEventW.restype = wt.HANDLE
    k.SetEvent.argtypes = k.CloseHandle.argtypes = [wt.HANDLE]
    k.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    return k


def claim(tries=15):
    """Handle to keep while running, or None when another instance is running and has been told to show itself.

    An instance that is quitting no longer answers but still holds the event, so retry until it is gone.
    """
    k = _kernel32()
    for _ in range(tries):
        handle = k.CreateEventW(None, False, False, NAME)  # auto-reset: consumed by the instance that waits
        if ctypes.get_last_error() != ERROR_ALREADY_EXISTS:
            return handle
        ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)  # only the process the user just started may grant it
        k.SetEvent(handle)
        time.sleep(1)
        answered = k.WaitForSingleObject(handle, 0) != 0
        k.CloseHandle(handle)
        if answered:
            return None
    return None


def watch(handle, stop, on_show):
    """Call `on_show` for every later launch, until `stop` is set."""
    k = _kernel32()
    while not stop.is_set():
        if k.WaitForSingleObject(handle, 300) == 0 and not stop.is_set():
            on_show()
