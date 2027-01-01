#!/usr/bin/env python3
"""Download, verify and stage the pinned Linux llama.cpp RPC GPU runtimes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verified_download(url: str, target: Path, expected_size: int, expected_hash: str) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size == expected_size and sha256(target) == expected_hash:
        return target
    partial = target.with_suffix(target.suffix + ".part")
    partial.unlink(missing_ok=True)
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(url, headers={"User-Agent": "HighNet-Linux-Packager"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        if size != expected_size or digest.hexdigest() != expected_hash:
            raise RuntimeError(f"Upstream archive failed pinned size/SHA-256 check: {target.name}")
        os.replace(partial, target)
        return target
    except Exception:
        partial.unlink(missing_ok=True)
        raise


def extract_release_archive(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["tar", "-xzf", str(archive), "--strip-components=1", "-C", str(destination)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Could not extract {archive.name}: {result.stderr.strip()[-1000:]}")


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: bundle-llama-runtime.py <stage-root> <cache-dir>", file=sys.stderr)
        return 2
    stage_root, cache_root = (Path(arg).resolve() for arg in sys.argv[1:])
    source_root = Path(__file__).resolve().parents[2]
    assets = json.loads((Path(__file__).with_name("llama-runtime-assets.json")).read_text(encoding="utf-8"))
    runtime_root = stage_root / "opt/highnet/llama-runtime"
    shutil.rmtree(runtime_root, ignore_errors=True)
    runtime_root.mkdir(parents=True, exist_ok=True)
    release_url = f"{assets['upstream']}/releases/download/{assets['release']}"
    for key in ("vulkan", "cuda"):
        entry = assets["backends"][key]
        archive = verified_download(
            f"{release_url}/{entry['archive']}", cache_root / entry["archive"],
            entry["archive_size"], entry["archive_sha256"],
        )
        backend_dir = runtime_root / entry["directory"]
        extract_release_archive(archive, backend_dir)
        if key == "cuda":
            runtime_archive = verified_download(
                f"{release_url}/{entry['runtime_archive']}", cache_root / entry["runtime_archive"],
                entry["runtime_archive_size"], entry["runtime_archive_sha256"],
            )
            extract_release_archive(runtime_archive, backend_dir)
        server = backend_dir / assets["server_executable"]["relative_path"]
        if not server.is_file():
            raise RuntimeError(f"{key} bundle is missing {server.name}")
        os.chmod(server, os.stat(server).st_mode | 0o111)
        missing = [name for name in entry["required_files"] if not (backend_dir / name).is_file()]
        if missing:
            raise RuntimeError(f"{key} bundle is missing required runtime files: {', '.join(missing)}")
        entry["server_sha256"] = sha256(server)
    manifest_path = runtime_root / "MANIFEST.json"
    manifest_path.write_text(json.dumps(assets, indent=2) + "\n", encoding="utf-8")
    os.chmod(manifest_path, 0o644)
    license_path = runtime_root / "vulkan" / "LICENSE"
    if license_path.is_file():
        shutil.copyfile(license_path, runtime_root / "LICENSE")
        os.chmod(runtime_root / "LICENSE", 0o644)
    shutil.copyfile(source_root / "linux/packaging/llama-runtime-UPSTREAM.md", runtime_root / "UPSTREAM.md")
    os.chmod(runtime_root / "UPSTREAM.md", 0o644)
    print(f"Staged llama.cpp {assets['release']} CUDA 12.8 + Vulkan runtime at {runtime_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
