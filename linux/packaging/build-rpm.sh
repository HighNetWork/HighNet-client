#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "RPM build must run in a Linux environment (use WSL2 Fedora from Windows)." >&2
  exit 1
fi
if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "HighNet Linux packages currently support x86_64 only." >&2
  exit 1
fi

src_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
version="${HIGHNET_VERSION:-$(<"$src_root/VERSION")}"
out="${HIGHNET_DIST_DIR:-$src_root/linux/dist}"
mkdir -p "$out"
stage_parent="${HIGHNET_RPM_STAGE_PARENT:-$src_root/linux/build}"
mkdir -p "$stage_parent"
top_parent="${HIGHNET_RPM_TOP_PARENT:-${TMPDIR:-/tmp}}"
mkdir -p "$top_parent"
top="$(mktemp -d "$top_parent/highnet-rpm-top.XXXXXX")"
stage_tmp="$(mktemp -d "$stage_parent/rpm-stage.XXXXXX")"
buildroot_tmp="$(mktemp -d "$stage_parent/rpm-buildroot.XXXXXX")"
rpm_output_tmp="$(mktemp -d "$stage_parent/rpm-output.XXXXXX")"
trap 'rm -rf "$top" "$stage_tmp" "$buildroot_tmp" "$rpm_output_tmp"' EXIT
mkdir -p "$top/BUILD" "$top/BUILDROOT" "$top/RPMS/x86_64" "$top/SOURCES" "$top/SPECS" "$top/SRPMS"
HIGHNET_VERSION="$version" bash "$src_root/linux/packaging/build-stage.sh" "$stage_tmp/stage"
archive_root="$top/SOURCES/highnet-linux-$version"
mkdir -p "$archive_root"
cp -a "$stage_tmp/stage/." "$archive_root/"
find "$archive_root" -type d -exec chmod 0755 {} +
find "$archive_root" -type f -exec chmod 0644 {} +
chmod 0755 "$archive_root/usr/bin/highnet-gui" "$archive_root/usr/bin/highnet-vm" \
  "$archive_root/usr/bin/highnet-tui" "$archive_root/opt/highnet/highnet-tui-runtime" \
  "$archive_root"/opt/highnet/llama-runtime/*/ggml-rpc-server
optional_executables=()
for path in \
  "$archive_root/opt/highnet/lupine-runtime/lupine_driver_server" \
  "$archive_root/opt/highnet/guest-tools/install-lupine-client.sh" \
  "$archive_root/opt/highnet/guest-tools/lupine_cuda_smoke.py"; do
  if [[ -f "$path" ]]; then optional_executables+=("$path"); fi
done
if ((${#optional_executables[@]})); then
  chmod 0755 "${optional_executables[@]}"
fi
tar -C "$top/SOURCES" -czf "$top/SOURCES/highnet-linux-$version.tar.gz" "highnet-linux-$version"
# Keep only the compressed source archive for rpmbuild; the staged tree and
# unpacked SOURCES copy are redundant and otherwise raise peak disk usage by 2x.
rm -rf -- "$archive_root" "$stage_tmp"
sed "s/^Version:        1\.0\.0$/Version:        $version/" "$src_root/linux/packaging/highnet.spec" > "$top/SPECS/highnet.spec"
rpmbuild -bb --define "_topdir $top" --define "_buildrootdir $buildroot_tmp" \
  --define "_rpmdir $rpm_output_tmp" --define '_binary_payload w3.zstdio' \
  "$top/SPECS/highnet.spec"
rpm_file="$(find "$rpm_output_tmp" -type f -name '*.rpm' -print -quit)"
[[ -n "$rpm_file" ]] || { echo "rpmbuild did not produce an RPM" >&2; exit 1; }
rpm_name="$(basename "$rpm_file")"
rpm_tmp="$out/.${rpm_name}.tmp"
mv "$rpm_file" "$rpm_tmp"
mv -f "$rpm_tmp" "$out/$rpm_name"
echo "$out/$rpm_name"
