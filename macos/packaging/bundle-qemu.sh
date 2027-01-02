#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 2 ]]; then echo "Usage: bundle-qemu.sh BUILD_ROOT BUNDLE_ROOT" >&2; exit 2; fi
work="$1"; bundle="$2"; version=11.2.0
archive="$work/qemu-$version.tar.xz"; source_dir="$work/qemu-source-$version"
build_dir="$work/qemu-build-$version"; install_dir="$work/qemu-install-$version"
url="https://download.qemu.org/qemu-$version.tar.xz"
sha256="baae6eac4a6dbeffaff194e23f0fe7f72514480071bb2d0f0e9b70c3b4aaded5"
for tool in curl ninja meson python3 otool install_name_tool; do
  command -v "$tool" >/dev/null || { echo "$tool is required for the bundled QEMU build" >&2; exit 1; }
done
mkdir -p "$work"
if [[ ! -f "$archive" ]]; then curl --fail --location --retry 3 --output "$archive" "$url"; fi
printf '%s  %s\n' "$sha256" "$archive" | shasum -a 256 -c -
if [[ ! -x "$source_dir/configure" ]]; then
  rm -rf "$source_dir"; mkdir -p "$source_dir"
  tar -xJf "$archive" --strip-components=1 -C "$source_dir"
fi
sed -i '' '/^"wheel" = /d' "$source_dir/pythondeps.toml"
sed -i '' '/^\[meson\]/,/^\[/{s/installed = "1\.12\.0"/installed = "1.6.1"/;}' "$source_dir/pythondeps.toml"
mkdir -p "$source_dir/python/wheels"
# QEMU configures its Python helper environment from this local wheel cache.
# Its source archive carries qemu.qmp but not setuptools, so provide the
# required build-time wheel instead of allowing an offline configure failure.
python3 -m pip wheel --no-deps --wheel-dir "$source_dir/python/wheels" 'setuptools>=63.1.0,<82'
python3 -m pip wheel --no-deps --wheel-dir "$source_dir/python/wheels" 'meson==1.6.1'
rm -rf "$build_dir" "$install_dir" "$bundle"
mkdir -p "$build_dir" "$install_dir" "$bundle/bin" "$bundle/lib" "$bundle/share"
# QEMU's Meson warning probes pass GCC-only flags to Apple Clang. Remove only
# Meson's fatal unknown-warning switch; unsupported warning flags remain warnings.
cxx_wrapper="$work/clang-cxx-no-unknown-warning-error"
cat >"$cxx_wrapper" <<'EOF'
#!/bin/bash
args=()
for arg in "$@"; do
  case "$arg" in
    -Werror=unknown-warning-option) ;;
    *) args+=("$arg") ;;
  esac
done
exec /usr/bin/clang++ "${args[@]}"
EOF
chmod 0755 "$cxx_wrapper"
(
  cd "$build_dir"
  CXX="$cxx_wrapper" "$source_dir/configure" --prefix="$install_dir" --target-list=x86_64-softmmu \
    --disable-download --disable-guest-agent --enable-slirp --enable-capstone \
    --disable-fdt --disable-sdl --disable-gtk --enable-cocoa \
    --enable-relocatable --enable-strip --disable-werror
)
ninja -C "$build_dir" -j"$(sysctl -n hw.ncpu)"
ninja -C "$build_dir" install
cp "$install_dir/bin/qemu-system-x86_64" "$install_dir/bin/qemu-img" "$bundle/bin/"
if [[ -d "$install_dir/share/qemu" ]]; then cp -R "$install_dir/share/qemu" "$bundle/share/qemu"; fi
if [[ -d "$install_dir/lib/qemu" ]]; then cp -R "$install_dir/lib/qemu" "$bundle/lib/qemu"; fi

# Resolve and bundle non-system dylibs, then rewrite their IDs and load paths.
python3 - "$bundle" "$install_dir" <<'PY'
import re, shutil, subprocess, sys
from pathlib import Path
bundle, install = map(lambda value: Path(value).resolve(), sys.argv[1:])
bindir, libdir = bundle / "bin", bundle / "lib"
queue, seen = [*bindir.glob("*"), *libdir.rglob("*.dylib")], set()
def output(*args): return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)
def rpaths(binary):
    lines, result = output("otool", "-l", str(binary)).splitlines(), []
    for i, line in enumerate(lines):
        if line.strip() == "cmd LC_RPATH":
            for entry in lines[i + 1:i + 5]:
                match = re.match(r"\s*path\s+(\S+)", entry)
                if match: result.append(match.group(1)); break
    return result
def resolve(binary, name):
    if name.startswith(("/System/Library/", "/usr/lib/")): return None
    candidates = []
    if name.startswith("@loader_path/"): candidates.append(binary.parent / name[13:])
    elif name.startswith("@executable_path/"): candidates.append(bindir / name[17:])
    elif name.startswith("@rpath/"):
        suffix = name[7:]
        for root in rpaths(binary):
            if root.startswith("@loader_path/"): candidates.append(binary.parent / root[13:] / suffix)
            elif root.startswith("@executable_path/"): candidates.append(bindir / root[17:] / suffix)
            elif root.startswith("/"): candidates.append(Path(root) / suffix)
    elif name.startswith("/"): candidates.append(Path(name))
    return next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
while queue:
    binary = queue.pop().resolve()
    if binary in seen or not binary.exists(): continue
    seen.add(binary)
    for line in output("otool", "-L", str(binary)).splitlines()[1:]:
        dep = line.strip().split(" (compatibility version", 1)[0]
        if not dep: continue
        source = resolve(binary, dep)
        if source is None:
            if dep.startswith(("/System/Library/", "/usr/lib/", "@rpath/", "@loader_path/", "@executable_path/")): continue
            raise SystemExit(f"Cannot resolve QEMU dependency {dep!r} from {binary}")
        if source == binary or source.is_relative_to(bundle): continue
        target = libdir / source.name
        if not target.exists(): shutil.copy2(source, target)
        subprocess.run(["install_name_tool", "-change", dep, f"@rpath/{target.name}", str(binary)], check=True)
        queue.append(target)
for binary in [*bindir.glob("*"), *libdir.rglob("*.dylib")]:
    if not binary.is_file() or binary.is_symlink(): continue
    if binary.suffix == ".dylib": subprocess.run(["install_name_tool", "-id", f"@rpath/{binary.name}", str(binary)], check=True)
    for path in rpaths(binary):
        if path.startswith(("/usr/local/", "/opt/homebrew/")) or str(install) in path:
            subprocess.run(["install_name_tool", "-delete_rpath", path, str(binary)], check=True)
    local = "@executable_path/../lib" if binary.parent == bindir else "@loader_path"
    if local not in rpaths(binary): subprocess.run(["install_name_tool", "-add_rpath", local, str(binary)], check=True)
    for line in output("otool", "-L", str(binary)).splitlines()[1:]:
        dep = line.strip().split(" (compatibility version", 1)[0]
        if dep.startswith(("/usr/local/", "/opt/homebrew/")) or str(install) in dep:
            raise SystemExit(f"Build-prefix dependency {dep!r} remains in {binary}")
PY
"$bundle/bin/qemu-system-x86_64" --version
"$bundle/bin/qemu-img" --help >/dev/null
echo "Bundled x86_64 QEMU and non-system dylibs in $bundle"
