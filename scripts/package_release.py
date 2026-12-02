"""Build portable Windows release folder, zip archive, and SHA256SUMS.txt."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = ROOT / "dist"
BUNDLE_DIR = DIST_DIR / "LAWBREAKER_404"
ZIP_PATH = DIST_DIR / "LAWBREAKER_404_Windows.zip"
SUMS_PATH = DIST_DIR / "SHA256SUMS.txt"


def main() -> None:
    repo_slug = os.environ.get("LAWBREAKER_GITHUB_REPO", "").strip()
    temp_repo_file = ROOT / "release_repo.txt"
    created_repo_file = False
    if repo_slug and not temp_repo_file.exists():
        temp_repo_file.write_text(repo_slug + "\n", encoding="utf-8")
        created_repo_file = True

    try:
        if BUNDLE_DIR.exists():
            shutil.rmtree(BUNDLE_DIR)
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(ROOT / "build_windows.spec")],
            cwd=str(ROOT),
            check=True,
        )

        # Include README & LICENSE at bundle root for clean end-user distribution
        for extra in ("README.md", "LICENSE"):
            src = ROOT / extra
            if src.exists():
                shutil.copy2(src, BUNDLE_DIR / extra)

        if ZIP_PATH.exists():
            ZIP_PATH.unlink()
        with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(BUNDLE_DIR.rglob("*")):
                if file_path.is_file():
                    arcname = Path("LAWBREAKER_404") / file_path.relative_to(BUNDLE_DIR)
                    zf.write(file_path, arcname.as_posix())

        digest = hashlib.sha256(ZIP_PATH.read_bytes()).hexdigest()
        SUMS_PATH.write_text(f"{digest}  {ZIP_PATH.name}\n", encoding="utf-8")
        print(f"Packaged: {ZIP_PATH} ({ZIP_PATH.stat().st_size:,} bytes)")
        print(f"SHA-256 : {digest}")
    finally:
        if created_repo_file and temp_repo_file.exists():
            temp_repo_file.unlink()


if __name__ == "__main__":
    main()
