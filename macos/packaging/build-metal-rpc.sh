#!/usr/bin/env bash
set -euo pipefail


if [[ $# -ne 2 ]]; then
  echo "Usage: build-metal-rpc.sh WORK_ROOT BUNDLE_ROOT" >&2
  exit 2
fi
work="$1"
bundle="$2"
version=b13070
commit=b40e0def70e260e59b1e065c9877db04197a2b08
archive="$work/llama-$version.tar.gz"
source_dir="$work/llama.cpp-$version"
build_dir="$work/llama-metal-build-$version"
url="https://github.com/ggml-org/llama.cpp/archive/$commit.tar.gz"
sha256=5e3f851b775a3c1409d8e6de643450bc9989848a93b853e9b98603106bb5481a


for tool in curl cmake ninja shasum otool install_name_tool python3; do
  command -v "$tool" >/dev/null || { echo "$tool is required for the pinned macOS Metal RPC build" >&2; exit 1; }
done
mkdir -p "$work"
work="$(cd "$work" && pwd)"
bundle_parent="$(dirname "$bundle")"
mkdir -p "$bundle_parent"
bundle="$(cd "$bundle_parent" && pwd)/$(basename "$bundle")"
if [[ ! -f "$archive" ]]; then
  curl --fail --location --retry 3 --output "$archive" "$url"
fi
printf '%s  %s\n' "$sha256" "$archive" | shasum -a 256 -c -
if [[ ! -f "$source_dir/CMakeLists.txt" ]]; then
  mkdir -p "$source_dir"
  tar -xzf "$archive" --strip-components=1 -C "$source_dir"
fi
if [[ -f "$bundle/MANIFEST.json" ]]; then
  python3 - "$bundle" "$commit" "$sha256" <<'PY'
import hashlib, json, platform, sys
from pathlib import Path
root = Path(sys.argv[1])
commit, source_sha = sys.argv[2:]
manifest = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
assert manifest.get("release") == "b13070" and manifest.get("source_commit") == commit
assert manifest.get("source_archive_sha256") == source_sha
assert manifest.get("host") == {"os": "darwin", "architecture": platform.machine()}
entries = [manifest.get("server_executable", {})] + manifest.get("libraries", [])
for entry in entries:
    path = (root / entry["relative_path"]).resolve()
    assert root.resolve() in path.parents and path.is_file()
    h = hashlib.sha256(path.read_bytes()).hexdigest()
    assert h == entry["sha256"]
assert (root / manifest["server_executable"]["relative_path"]).stat().st_mode & 0o111
PY
  echo "Reusing verified llama.cpp b13070 Metal bundle at $bundle"
  exit 0
fi
rm -rf "$bundle"
mkdir -p "$bundle/bin" "$bundle/lib"


cmake -S "$source_dir" -B "$build_dir" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_OSX_ARCHITECTURES="$(uname -m)" \
  -DCMAKE_OSX_DEPLOYMENT_TARGET=13.3 \
  -DGGML_METAL=ON \
  -DGGML_METAL_EMBED_LIBRARY=ON \
  -DGGML_RPC=ON \
  -DGGML_OPENMP=OFF \
  -DGGML_BLAS=OFF \
  -DGGML_NATIVE=OFF \
