"""Unit tests for GitHub Releases self-updater (CPU-only, CI-safe)."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import tempfile
from unittest import mock
import zipfile

from break_physics.updater import (
    UpdateManager,
    build_swap_batch_script,
    fetch_latest_release,
    is_newer_version,
    parse_sha256_manifest,
    parse_version,
    stage_update_archive,
)


def test_version_and_manifest_parsing() -> None:
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert is_newer_version("v1.0.1", "1.0.0")
    assert is_newer_version("v1.1.0", "1.0.9")
    assert not is_newer_version("v1.0.0", "1.0.0")
    assert not is_newer_version("v0.9.9", "1.0.0")

    digest = "a" * 64
    manifest = f"{digest}  LAWBREAKER_404_Windows.zip\n{'b' * 64}  other.zip\n"
    assert parse_sha256_manifest(manifest, "LAWBREAKER_404_Windows.zip") == digest
    assert parse_sha256_manifest(manifest, "missing.zip") is None
    print("[PASS] Version and SHA256 manifest parsing verified")


def test_fetch_latest_release_mocked() -> None:
    assert fetch_latest_release("OWNER/lawbreaker-404") is None

    fake_api = json.dumps(
        {
            "tag_name": "v1.0.2",
            "draft": False,
            "prerelease": False,
            "body": "Faster Stage 10 boss lasers\nFixed UI bug",
            "html_url": "https://github.com/test/repo/releases/tag/v1.0.2",
            "assets": [
                {
                    "name": "LAWBREAKER_404_Windows.zip",
                    "browser_download_url": "https://example.invalid/LAWBREAKER_404_Windows.zip",
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://example.invalid/SHA256SUMS.txt",
                },
            ],
        }
    ).encode("utf-8")
    digest = "c" * 64
    fake_sums = f"{digest}  LAWBREAKER_404_Windows.zip\n".encode("utf-8")

    class _FakeResp:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def read(self) -> bytes:
            return self._data

        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args) -> None:
            return None

    def _fake_urlopen(req, timeout=3.5, context=None):  # noqa: ANN001
        url = req.full_url
        return _FakeResp(fake_sums if "SHA256SUMS" in url else fake_api)

    with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        rel = fetch_latest_release("testuser/lawbreaker-404")
    assert rel is not None
    assert rel.tag_name == "v1.0.2"
    assert rel.expected_sha256 == digest
    assert rel.asset_name == "LAWBREAKER_404_Windows.zip"
    print("[PASS] Mocked GitHub Releases fetch verified")


def test_staging_sha256_zipslip_and_batch_script() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        good_zip = root / "good.zip"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("LAWBREAKER_404/LAWBREAKER_404.exe", b"MZ-dummy")
            zf.writestr("LAWBREAKER_404/assets/icon.ico", b"ICO")
        raw = buf.getvalue()
        good_zip.write_bytes(raw)
        good_sha = hashlib.sha256(raw).hexdigest()

        # Wrong SHA rejected
        try:
            stage_update_archive(good_zip, root / "staged_bad", expected_sha256="0" * 64)
            raise AssertionError("Expected checksum failure")
        except RuntimeError as exc:
            assert "Checksum mismatch" in str(exc)

        # Valid SHA extracts nested payload folder cleanly
        payload = stage_update_archive(good_zip, root / "staged_ok", expected_sha256=good_sha)
        assert (payload / "LAWBREAKER_404.exe").exists()

        # Zip-slip blocked
        evil_zip = root / "evil.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zf.writestr("../../outside.txt", b"bad")
        try:
            stage_update_archive(evil_zip, root / "staged_evil")
            raise AssertionError("Expected zip-slip rejection")
        except RuntimeError as exc:
            assert "Unsafe archive entry" in str(exc)

        bat = build_swap_batch_script(
            pid=1234,
            payload_dir=payload,
            install_dir=root / "install",
            exe_path=root / "install" / "LAWBREAKER_404.exe",
            cleanup_dir=root / "update",
        )
        assert "PID eq %PID%" in bat and "robocopy" in bat and "LAWBREAKER_404.exe" in bat

        # Dev-mode safety guard refuses to overwrite source tree
        mgr = UpdateManager(repo="test/repo", current_version="1.0.0")
        mgr.release = mock.MagicMock()
        mgr.state = "available"
        mgr.start_download_and_stage()
        assert mgr.state == "error" and "Dev mode" in mgr.message
    print("[PASS] Staging security, batch swap script & dev guard verified")


if __name__ == "__main__":
    test_version_and_manifest_parsing()
    test_fetch_latest_release_mocked()
    test_staging_sha256_zipslip_and_batch_script()
