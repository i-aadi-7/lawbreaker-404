"""Windows-specific Sticky Keys suppression guard while the game window has focus."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys


class WindowsStickyKeysGuard:
    """Suppresses Windows Sticky Keys 5x-Shift popup while focused, restoring exact OS state on unfocus/exit."""

    SPI_GETSTICKYKEYS = 0x003A
    SPI_SETSTICKYKEYS = 0x003B
    SKF_STICKYKEYSON = 0x00000001
    SKF_HOTKEYACTIVE = 0x00000004
    SKF_CONFIRMHOTKEY = 0x00000008

    class _STICKYKEYS(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD)]

    def __init__(self) -> None:
        self._active = False
        self._orig_flags = 0
        if sys.platform != "win32":
            return
        try:
            sk = self._STICKYKEYS(cbSize=ctypes.sizeof(self._STICKYKEYS))
            ok = ctypes.windll.user32.SystemParametersInfoW(self.SPI_GETSTICKYKEYS, sk.cbSize, ctypes.byref(sk), 0)
            if ok and (sk.dwFlags & self.SKF_STICKYKEYSON) == 0:
                self._orig_flags = sk.dwFlags
                self._active = True
        except Exception:
            self._active = False

    def suppress(self) -> None:
        if not self._active:
            return
        try:
            sk = self._STICKYKEYS(
                cbSize=ctypes.sizeof(self._STICKYKEYS),
                dwFlags=self._orig_flags & ~(self.SKF_HOTKEYACTIVE | self.SKF_CONFIRMHOTKEY),
            )
            ctypes.windll.user32.SystemParametersInfoW(self.SPI_SETSTICKYKEYS, sk.cbSize, ctypes.byref(sk), 0)
        except Exception:
            pass

    def restore(self) -> None:
        if not self._active:
            return
        try:
            sk = self._STICKYKEYS(cbSize=ctypes.sizeof(self._STICKYKEYS), dwFlags=self._orig_flags)
            ctypes.windll.user32.SystemParametersInfoW(self.SPI_SETSTICKYKEYS, sk.cbSize, ctypes.byref(sk), 0)
        except Exception:
            pass
