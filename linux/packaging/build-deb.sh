#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "DEB build must run in a Linux environment (use WSL2 Ubuntu/Debian from Windows)." >&2
  exit 1
fi
if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "HighNet Linux packages currently support x86_64 only." >&2
  exit 1
fi

src_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
out="$src_root/linux/dist"
work="$src_root/linux/build/deb"
version="${HIGHNET_VERSION:-$(<"$src_root/VERSION")}"
mkdir -p "$out" "$work"
stage_tmp="$(mktemp -d "$src_root/linux/build/deb-stage.XXXXXX")"
native_tmp=""
package_tmp="$out/.highnet_${version}_amd64.tmp.deb"
cleanup() {
  if [[ -n "$native_tmp" ]]; then rm -rf "$native_tmp"; fi
  rm -rf "$stage_tmp"
  rm -f "$package_tmp"
}
trap cleanup EXIT
HIGHNET_VERSION="$version" bash "$src_root/linux/packaging/build-stage.sh" "$stage_tmp/stage"
native_tmp="$(mktemp -d)"
package_root="$native_tmp/root"
cp -a "$stage_tmp/stage" "$package_root"
find "$package_root" -type d -exec chmod 0755 {} +
find "$package_root" -type f -exec chmod 0644 {} +
chmod 0755 "$package_root/usr/bin/highnet-gui" "$package_root/usr/bin/highnet-vm" \
  "$package_root/usr/bin/highnet-tui" "$package_root/opt/highnet/highnet-tui-runtime" \
  "$package_root"/opt/highnet/llama-runtime/*/ggml-rpc-server
optional_executables=()
for path in \
  "$package_root/opt/highnet/lupine-runtime/lupine_driver_server" \
  "$package_root/opt/highnet/guest-tools/install-lupine-client.sh" \
  "$package_root/opt/highnet/guest-tools/lupine_cuda_smoke.py"; do
  if [[ -f "$path" ]]; then optional_executables+=("$path"); fi
done
if ((${#optional_executables[@]})); then
  chmod 0755 "${optional_executables[@]}"
fi
install -d "$package_root/DEBIAN"
chmod 0755 "$package_root/DEBIAN"
cat >"$package_root/DEBIAN/control" <<EOF
Package: highnet
Version: $version
Section: net
Priority: optional
Architecture: amd64
Maintainer: HighNet
Depends: python3 (>= 3.10), python3-flask (>= 3.0), python3-cryptography (>= 41), qemu-system-x86, qemu-utils, xdg-utils
Description: HighNet Linux VM management GUI and TUI
 HighNet desktop and terminal interfaces for operating the HighNet Linux VM.
EOF
chmod 0644 "$package_root/DEBIAN/control"
dpkg-deb --root-owner-group --build -Zzstd -z3 "$package_root" "$package_tmp"
mv -f "$package_tmp" "$out/highnet_${version}_amd64.deb"
echo "$out/highnet_${version}_amd64.deb"
