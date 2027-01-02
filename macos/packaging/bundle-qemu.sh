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
# QEMU's Meson warning probes can pass GCC-only flags to Apple Clang. Keep
# those probes non-fatal while leaving QEMU's own warnings-as-errors disabled.
cxx_wrapper="$work/clang-cxx-no-unknown-warning-error"
cat >"$cxx_wrapper" <<'EOF'
#!/bin/sh
exec /usr/bin/clang++ "$@" -Wno-error=unknown-warning-option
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
