# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for portable Windows release folder: dist/LAWBREAKER_404/LAWBREAKER_404.exe"""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)

datas = [(str(ROOT / "assets"), "assets")]
repo_cfg = ROOT / "release_repo.txt"
if repo_cfg.exists():
    datas.append((str(repo_cfg), "."))

binaries = []
hiddenimports = ["break_physics.updater"]

for pkg in ("moderngl", "glcontext", "certifi"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

a = Analysis(
    [str(ROOT / "src" / "break_physics" / "main.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LAWBREAKER_404",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "assets" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="LAWBREAKER_404",
)
