#!/usr/bin/env python3
"""Refresh embedded Metal payload hashes after macOS code signing."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: finalize-metal-manifest.py METAL_RUNTIME_ROOT")
    root = Path(sys.argv[1]).resolve()
    manifest_path = root / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or manifest.get("release") != "b13070" or manifest.get("backend") != "metal":
        raise SystemExit("Refusing to finalize an unsupported Metal runtime manifest")
    entries = [manifest.get("server_executable", {}), *manifest.get("libraries", [])]
    if len(entries) < 2:
        raise SystemExit("Metal runtime manifest is incomplete")
    for entry in entries:
        relative = entry.get("relative_path")
        if not isinstance(relative, str):
            raise SystemExit("Metal runtime manifest entry has no relative path")
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            raise SystemExit(f"Metal runtime entry escapes its bundle or is missing: {relative}")
        entry["sha256"] = digest(path)
    server = root / manifest["server_executable"]["relative_path"]
    if not server.stat().st_mode & 0o111:
        raise SystemExit("Bundled Metal RPC server is not executable")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
