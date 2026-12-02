"""CLI entry point for LAWBREAKER // 404 with DPI awareness, crash logging, and GPU preflight."""

from __future__ import annotations

import ctypes
import sys
import traceback
import pygame

from break_physics.game import BreakPhysicsGame
from break_physics.save_data import default_save_path


CRASH_LOG = default_save_path().parent / "crash.log"


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _show_fatal_dialog(title: str, message: str) -> None:
    print(f"{title}: {message}")
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
        except Exception:
            pass


def main() -> None:
    _enable_dpi_awareness()
    game: BreakPhysicsGame | None = None
    try:
        game = BreakPhysicsGame()
        game.run()
    except Exception as exc:
        tb = traceback.format_exc()
        try:
            CRASH_LOG.parent.mkdir(parents=True, exist_ok=True)
            CRASH_LOG.write_text(tb, encoding="utf-8")
        except OSError:
            pass
        _show_fatal_dialog("LAWBREAKER // 404 — Startup Error", f"{exc}\n\nDetails saved to:\n{CRASH_LOG}")
    finally:
        if game is not None:
            game._restore_window_pos()
        pygame.quit()


if __name__ == "__main__":
    main()
