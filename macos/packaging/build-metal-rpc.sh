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
  -DGGML_BACKEND_DL=OFF \
  -DLLAMA_BUILD_TOOLS=ON \
  -DLLAMA_BUILD_EXAMPLES=OFF \
  -DLLAMA_BUILD_SERVER=OFF \
  -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_APP=OFF
cmake --build "$build_dir" --target ggml-rpc-server --parallel "${HIGHNET_BUILD_JOBS:-2}"

cp "$build_dir/bin/ggml-rpc-server" "$bundle/bin/ggml-rpc-server"
for library in libggml.1.dylib libggml-base.1.dylib libggml-cpu.1.dylib libggml-metal.1.dylib libggml-rpc.1.dylib; do
  test -f "$build_dir/bin/$library" || { echo "Missing required Metal RPC library: $library" >&2; exit 1; }
  cp "$build_dir/bin/$library" "$bundle/lib/$library"
done
cp "$source_dir/LICENSE" "$bundle/LICENSE.llama.cpp"

server="$bundle/bin/ggml-rpc-server"
install_name_tool -delete_rpath "$build_dir/bin" "$server"
install_name_tool -add_rpath '@executable_path/../lib' "$server"
for library in "$bundle"/lib/*.dylib; do
  install_name_tool -id "@rpath/$(basename "$library")" "$library"
  if otool -l "$library" | grep -F "$build_dir/bin" >/dev/null; then
    install_name_tool -delete_rpath "$build_dir/bin" "$library"
  fi
  if ! otool -l "$library" | grep -F '@loader_path' >/dev/null; then
    install_name_tool -add_rpath '@loader_path' "$library"
  fi
done

python3 - "$bundle" "$commit" "$sha256" <<'PY'
import hashlib
import json
import platform
import sys
from pathlib import Path
root = Path(sys.argv[1])
commit, source_sha = sys.argv[2:]
def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()
server = root / 'bin' / 'ggml-rpc-server'
manifest = {
    'schema_version': 1,
    'release': 'b13070',
    'upstream': 'https://github.com/ggml-org/llama.cpp',
    'source_commit': commit,
    'source_archive_sha256': source_sha,
    'host': {'os': 'darwin', 'architecture': platform.machine()},
    'backend': 'metal',
    'server_executable': {'relative_path': 'bin/ggml-rpc-server', 'sha256': sha(server)},
    'libraries': [
        {'relative_path': p.relative_to(root).as_posix(), 'sha256': sha(p)}
        for p in sorted((root / 'lib').glob('*.dylib'))
    ],
}
(root / 'MANIFEST.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
PY

"$server" --help >/dev/null
for binary in "$server" "$bundle"/lib/*.dylib; do
  otool -L "$binary" | tail -n +2 | grep -E '/opt/homebrew/|/usr/local/|HighNet-release-final' && { echo "Non-portable load reference in $binary" >&2; exit 1; } || true
done
printf 'Built llama.cpp %s Metal RPC bundle at %s\n' "$version" "$bundle"
