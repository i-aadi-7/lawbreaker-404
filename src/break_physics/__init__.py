"""LAWBREAKER // 404 — Unfair Physics-Breaking Rage Platformer."""

from __future__ import annotations

import os
from pathlib import Path
import sys

__version__ = "1.0.0"
DEFAULT_GITHUB_REPO = "i-aadi-7/lawbreaker-404"


def get_github_repo() -> str:
    """Returns the configured 'owner/repo' slug for GitHub Releases update checks."""
    env_repo = os.environ.get("LAWBREAKER_GITHUB_REPO", "").strip()
    if env_repo:
        return env_repo
    cfg = resource_path("release_repo.txt")
    if cfg.exists():
        try:
            txt = cfg.read_text(encoding="utf-8").strip()
            if txt:
                return txt
        except OSError:
            pass
    return DEFAULT_GITHUB_REPO


def resource_path(relative: str) -> Path:
    """Resolves bundled data files both in source checkout and frozen PyInstaller builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / relative
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / relative
    return Path(__file__).resolve().parents[2] / relative
