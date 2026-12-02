"""Non-blocking GitHub Releases client and Windows self-updater for LAWBREAKER // 404."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import ssl
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile

from break_physics import __version__, get_github_repo
from break_physics.save_data import default_save_path


def parse_version(tag: str) -> tuple[int, ...]:
    """Parses 'v1.2.3' or '1.2.3-beta' into a numeric comparison tuple."""
    core = tag.strip().lstrip("vV").split("-", 1)[0]
    nums = [int(m) for m in re.findall(r"\d+", core)]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_tag: str, current_version: str = __version__) -> bool:
    rem = list(parse_version(remote_tag))
    cur = list(parse_version(current_version))
    width = max(len(rem), len(cur))
    rem.extend([0] * (width - len(rem)))
    cur.extend([0] * (width - len(cur)))
    return tuple(rem) > tuple(cur)


def parse_sha256_manifest(text: str, filename: str) -> str | None:
    """Extracts the 64-char hex digest matching `filename` from SHA256SUMS.txt."""
    target = Path(filename).name.lower()
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            entry_name = Path(parts[-1].lstrip("*")).name.lower()
            if entry_name == target:
                return parts[0].lower()
    return None


def _is_safe_zip_member(name: str) -> bool:
    p = PurePosixPath(name.replace("\\", "/"))
    return not p.is_absolute() and ".." not in p.parts


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore[import-not-found]

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


@dataclass
class ReleaseInfo:
    tag_name: str
    version: str
    notes: str
    asset_name: str
    download_url: str
    expected_sha256: str | None = None
    html_url: str = ""


def fetch_latest_release(repo: str, timeout: float = 3.5) -> ReleaseInfo | None:
    """Queries GitHub Releases API for the latest release containing a Windows .zip asset."""
    slug = repo.strip()
    if not slug or "/" not in slug or slug.startswith("OWNER/"):
        return None

    api_url = f"https://api.github.com/repos/{slug}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Lawbreaker404-Updater/{__version__}",
    }
    ctx = _ssl_context()
    req = urllib.request.Request(api_url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    if payload.get("draft") or payload.get("prerelease"):
        return None

    tag = str(payload.get("tag_name", "")).strip()
    if not tag:
        return None

    assets = payload.get("assets") or []
    zip_asset = None
    sha_asset = None
    for asset in assets:
        name = str(asset.get("name", ""))
        lower = name.lower()
        if lower == "sha256sums.txt":
            sha_asset = asset
        elif lower.endswith(".zip") and ("windows" in lower or "lawbreaker" in lower):
            if zip_asset is None or "windows" in lower:
                zip_asset = asset

    if zip_asset is None:
        return None

    asset_name = str(zip_asset.get("name", ""))
    dl_url = str(zip_asset.get("browser_download_url", ""))
    if not dl_url:
        return None

    expected_sha: str | None = None
    if sha_asset and sha_asset.get("browser_download_url"):
        try:
            sreq = urllib.request.Request(str(sha_asset["browser_download_url"]), headers=headers)
            with urllib.request.urlopen(sreq, timeout=timeout, context=ctx) as sresp:
                manifest = sresp.read().decode("utf-8", errors="replace")
            expected_sha = parse_sha256_manifest(manifest, asset_name)
        except Exception:
            expected_sha = None

    raw_notes = str(payload.get("body") or "").strip().splitlines()
    first_line = raw_notes[0][:72] if raw_notes else "New build available on GitHub Releases."
    return ReleaseInfo(
        tag_name=tag,
        version=tag.lstrip("vV"),
        notes=first_line,
        asset_name=asset_name,
        download_url=dl_url,
        expected_sha256=expected_sha,
        html_url=str(payload.get("html_url", f"https://github.com/{slug}/releases/latest")),
    )


def _locate_payload_root(extracted_dir: Path, exe_name: str) -> Path:
    if (extracted_dir / exe_name).exists():
        return extracted_dir
    children = [p for p in extracted_dir.iterdir() if p.is_dir()]
    if len(children) == 1:
        return children[0]
    return extracted_dir


def stage_update_archive(zip_path: Path, stage_dir: Path, expected_sha256: str | None = None) -> Path:
    """Verifies optional SHA-256, guards against Zip-Slip, extracts archive, and returns payload dir."""
    if expected_sha256:
        digest = hashlib.sha256(zip_path.read_bytes()).hexdigest().lower()
        if digest != expected_sha256.lower():
            raise RuntimeError(f"Checksum mismatch (expected {expected_sha256[:12]}, got {digest[:12]})")

    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
    stage_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if not _is_safe_zip_member(info.filename):
                raise RuntimeError(f"Unsafe archive entry path: {info.filename}")
        zf.extractall(stage_dir)

    return _locate_payload_root(stage_dir, "LAWBREAKER_404.exe")


def _can_write_install_dir(install_dir: Path) -> bool:
    probe = install_dir / f".update_write_test_{os.getpid()}"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def build_swap_batch_script(
    pid: int,
    payload_dir: Path,
    install_dir: Path,
    exe_path: Path,
    cleanup_dir: Path,
) -> str:
    """Creates a Windows batch script that waits for `pid` to exit, updates files, and relaunches."""
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        f'set "PID={pid}"\r\n'
        f'set "SRC={payload_dir}"\r\n'
        f'set "DST={install_dir}"\r\n'
        f'set "EXE={exe_path}"\r\n'
        f'set "TMP={cleanup_dir}"\r\n'
        "set /a TRIES=0\r\n"
        ":waitloop\r\n"
        'tasklist /FI "PID eq %PID%" 2>NUL | find /I "%PID%" >NUL\r\n'
        "if errorlevel 1 goto copyfiles\r\n"
        "set /a TRIES+=1\r\n"
        "if %TRIES% GEQ 25 goto copyfiles\r\n"
        "ping -n 2 127.0.0.1 >NUL\r\n"
        "goto waitloop\r\n"
        ":copyfiles\r\n"
        'robocopy "%SRC%" "%DST%" /E /R:4 /W:1 /NFL /NDL /NJH /NJS /NP >NUL\r\n'
        "if errorlevel 8 (\r\n"
        '  xcopy "%SRC%\\*" "%DST%\\" /E /Y /I /Q >NUL\r\n'
        ")\r\n"
        'start "" "%EXE%"\r\n'
        'rmdir /S /Q "%TMP%" 2>NUL\r\n'
        'del "%~f0" 2>NUL\r\n'
    )


class UpdateManager:
    """Thread-safe controller bridging GitHub Releases checks with the Pygame Title UI."""

    def __init__(self, repo: str | None = None, current_version: str = __version__) -> None:
        self.repo = repo if repo is not None else get_github_repo()
        self.current_version = current_version
        self._lock = threading.Lock()
        self.state = "idle"  # "idle"|"checking"|"available"|"up_to_date"|"downloading"|"ready_to_restart"|"error"|"unconfigured"
        self.release: ReleaseInfo | None = None
        self.progress = 0.0
        self.message = ""
        self.dismissed = False
        self._script_path: Path | None = None

    def snapshot(self) -> tuple[str, ReleaseInfo | None, float, str, bool]:
        with self._lock:
            return (self.state, self.release, self.progress, self.message, self.dismissed)

    def dismiss(self) -> None:
        with self._lock:
            self.dismissed = True

    def start_check_async(self, manual: bool = False) -> None:
        with self._lock:
            if self.state in ("checking", "downloading", "ready_to_restart"):
                return
            if not self.repo or "/" not in self.repo or self.repo.startswith("OWNER/"):
                self.state = "unconfigured"
                self.message = "Set GitHub repo in __init__.py to enable auto-updates" if manual else ""
                return
            self.state = "checking"
            self.dismissed = False
            self.message = "Checking GitHub Releases..."

        t = threading.Thread(target=self._check_worker, args=(manual,), daemon=True)
        t.start()

    def _check_worker(self, manual: bool) -> None:
        try:
            rel = fetch_latest_release(self.repo)
            with self._lock:
                if rel is None:
                    self.state = "up_to_date"
                    self.message = "No published Windows release found." if manual else ""
                elif is_newer_version(rel.tag_name, self.current_version):
                    self.release = rel
                    self.state = "available"
                    self.message = f"Update {rel.tag_name} available!"
                else:
                    self.release = rel
                    self.state = "up_to_date"
                    self.message = f"Up to date (v{self.current_version})" if manual else ""
        except Exception as exc:
            with self._lock:
                self.state = "error" if manual else "idle"
                self.message = f"Update check failed: {exc}" if manual else ""

    def start_download_and_stage(self) -> None:
        with self._lock:
            if self.state in ("downloading", "ready_to_restart") or self.release is None:
                return
            if not getattr(sys, "frozen", False):
                self.state = "error"
                self.message = "Dev mode: pull git changes or run packaged .exe to auto-update."
                return
            if sys.platform != "win32":
                self.state = "error"
                self.message = "Self-update is only supported on Windows .exe builds."
                return
            install_dir = Path(sys.executable).resolve().parent
            if not _can_write_install_dir(install_dir):
                self.state = "error"
                self.message = "Folder is write-protected. Move game out of Program Files to auto-update."
                return
            self.state = "downloading"
            self.progress = 0.0
            self.message = f"Downloading {self.release.tag_name}..."
            rel = self.release

        t = threading.Thread(target=self._download_worker, args=(rel,), daemon=True)
        t.start()

    def _download_worker(self, rel: ReleaseInfo) -> None:
        update_root = default_save_path().parent / "update"
        update_root.mkdir(parents=True, exist_ok=True)
        zip_path = update_root / "package.zip"
        stage_dir = update_root / "staged"
        try:
            headers = {"User-Agent": f"Lawbreaker404-Updater/{self.current_version}"}
            req = urllib.request.Request(rel.download_url, headers=headers)
            ctx = _ssl_context()
            with urllib.request.urlopen(req, timeout=20.0, context=ctx) as resp:
                total = int(resp.headers.get("Content-Length", "0") or 0)
                done = 0
                with zip_path.open("wb") as fh:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        if total > 0:
                            with self._lock:
                                self.progress = min(0.95, done / total)

            with self._lock:
                self.progress = 0.96
                self.message = "Verifying checksum & unpacking..."

            payload_dir = stage_update_archive(zip_path, stage_dir, rel.expected_sha256)
            exe_path = Path(sys.executable).resolve()
            install_dir = exe_path.parent
            bat_path = update_root / "apply_update.bat"
            bat_text = build_swap_batch_script(
                pid=os.getpid(),
                payload_dir=payload_dir,
                install_dir=install_dir,
                exe_path=exe_path,
                cleanup_dir=update_root,
            )
            bat_path.write_text(bat_text, encoding="ascii")

            with self._lock:
                self._script_path = bat_path
                self.progress = 1.0
                self.state = "ready_to_restart"
                self.message = f"Installing {rel.tag_name} and restarting..."
        except Exception as exc:
            try:
                zip_path.unlink(missing_ok=True)
            except OSError:
                pass
            with self._lock:
                self.state = "error"
                self.message = f"Update failed: {exc}"

    def launch_swap_and_should_exit(self) -> bool:
        with self._lock:
            if self.state != "ready_to_restart" or self._script_path is None:
                return False
            script = self._script_path
            self._script_path = None
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(["cmd.exe", "/c", str(script)], creationflags=creationflags, close_fds=True)
        return True
