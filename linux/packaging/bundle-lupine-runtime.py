#!/usr/bin/env python3
"""Stage a locally built, pinned Linux LUPINE PR #615 host server."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

RELEASE = "pr615-a619857296df510f8f9055b8e1705339c81646f7-linux-cuda-11.8"
SOURCE_COMMIT = "a619857296df510f8f9055b8e1705339c81646f7"
SOURCE_ARCHIVE_SHA256 = "f526ede95bc646431d82fd859ed3d09dadc9208350eccdd1ffa8cf7aea07a18f"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    if len(sys.argv) not in (3, 4):
        print("usage: bundle-lupine-runtime.py <stage-root> <server-binary> [upstream-license]", file=sys.stderr)
        return 2
    stage_root = Path(sys.argv[1]).resolve()
    source = Path(sys.argv[2]).resolve()
    if not source.is_file() or not os.access(source, os.X_OK):
        raise RuntimeError(f"LUPINE server is missing or not executable: {source}")
    runtime = stage_root / "opt/highnet/lupine-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    server = runtime / "lupine_driver_server"
    shutil.copyfile(source, server)
    os.chmod(server, 0o755)
    manifest = {
        "schema_version": 1,
        "release": RELEASE,
        "source_commit": SOURCE_COMMIT,
        "source_archive_sha256": SOURCE_ARCHIVE_SHA256,
        "host": {"os": "linux", "architecture": "x86_64"},
        "server_executable": {
            "relative_path": "lupine_driver_server",
            "sha256": sha256(server),
        },
        "bind_address": "127.0.0.1",
        "port": 14833,
        "cuda_toolkit": "11.8",
    }
    manifest_path = runtime / "MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.chmod(manifest_path, 0o644)
    if len(sys.argv) == 4:
        license_source = Path(sys.argv[3]).resolve()
        if not license_source.is_file():
            raise RuntimeError(f"LUPINE upstream license is missing: {license_source}")
        shutil.copyfile(license_source, runtime / "LICENSE")
        os.chmod(runtime / "LICENSE", 0o644)
    (runtime / "UPSTREAM.md").write_text(
        "# Linux LUPINE RPC runtime\n\n"
        f"- Source commit: `{SOURCE_COMMIT}` (PR #615).\n"
        "- Linux x86_64 host server, built with CUDA 11.8.\n"
        "- The Linux adaptation binds to `127.0.0.1`; QEMU SLIRP guestfwd is the only guest path.\n"
        "- Matching PR #615 Linux guest client is required; do not pair with the newer v2.3.6 client.\n"
        "- Linux host binary is built from source, not downloaded as an opaque upstream asset.\n",
        encoding="utf-8",
    )
    os.chmod(runtime / "UPSTREAM.md", 0o644)
    print(f"Staged Linux LUPINE runtime {RELEASE}; server SHA-256 {manifest['server_executable']['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
