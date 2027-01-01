#!/usr/bin/env bash
set -euo pipefail

src_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
version="${HIGHNET_VERSION:-$(<"$src_root/VERSION")}"
case "$(uname -m)" in
  x86_64) arch=x86_64; bun_target=bun-darwin-x64 ;;
  arm64|aarch64) arch=arm64; bun_target=bun-darwin-arm64 ;;
  *) echo "Unsupported macOS build architecture: $(uname -m)" >&2; exit 1 ;;
esac
work="$src_root/macos/build/$arch"
dist="$src_root/macos/dist"
mkdir -p "$work" "$dist"

command -v bun >/dev/null || { echo "Bun is required to build the macOS TUI" >&2; exit 1; }
command -v npm >/dev/null || { echo "Node.js and npm are required to build the macOS frontend" >&2; exit 1; }
command -v python3 >/dev/null || { echo "Python 3 is required to build the macOS GUI" >&2; exit 1; }
node_major="$(node -p 'Number(process.versions.node.split(".")[0])')"
(( node_major >= 20 )) || { echo "Node.js 20 or newer is required" >&2; exit 1; }
[[ "$version" =~ ^[0-9A-Za-z.+~-]+$ ]] || { echo "Invalid HIGHNET_VERSION: $version" >&2; exit 1; }

npm ci --prefix "$src_root/frontend"
npm --prefix "$src_root/frontend" run build
(cd "$src_root/tui" && bun install --frozen-lockfile && bun run test && bun run scripts/generate-notices.ts)
runtime="$work/highnet-tui-runtime"
(cd "$src_root/tui" && bun build --compile --target="$bun_target" --outfile="$runtime" src/main.ts)
chmod 0755 "$runtime"

qemu_bundle="$work/qemu-bundle"
bash "$src_root/macos/packaging/bundle-qemu.sh" "$work" "$qemu_bundle"
metal_work="$work/metal-rpc-work"
metal_bundle="$work/metal-runtime"
bash "$src_root/macos/packaging/build-metal-rpc.sh" "$metal_work" "$metal_bundle"

python_bin="$work/venv/bin/python"
if [[ ! -x "$python_bin" ]]; then
  python3 -m venv "$work/venv"
fi
"$python_bin" -m pip install --upgrade pip
printf '%s\n' 'cryptography<50' >"$work/constraints.txt"
"$python_bin" -m pip install --only-binary=cryptography -c "$work/constraints.txt" \
  -r "$src_root/requirements-linux.txt" 'pyinstaller>=6.0.0'

app_dist="$work/dist"
rm -f "$work/HighNet.spec"
"$python_bin" -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name HighNet --osx-bundle-identifier com.highnet.app \
  --paths "$src_root/linux" \
  --paths "$src_root" \
  --add-data "$src_root/frontend/dist:frontend" \
  --add-binary "$runtime:." \
  --add-data "$qemu_bundle:qemu" \
  --add-data "$metal_bundle:metal-runtime" \
  --collect-all flask --collect-all werkzeug --collect-all cryptography \
  --collect-all webview --collect-submodules webview.platforms.cocoa \
  --collect-submodules objc --collect-submodules Foundation --collect-submodules AppKit --collect-submodules WebKit \
  --hidden-import highnet_linux.tui_launcher \
  --distpath "$app_dist" --workpath "$work/pyinstaller-work" --specpath "$work" \
  "$src_root/macos/packaging/launcher.py"

app="$app_dist/HighNet.app"
executable="$app/Contents/MacOS/HighNet"
test -x "$executable"
# PyInstaller relocates Mach-O files found in --add-data directories into
# Frameworks, which breaks the relative paths in the Metal runtime manifest.
# Re-copy the verified runtime after freezing so its executable and manifest
# remain together under Resources/metal-runtime.
metal_runtime="$app/Contents/Resources/metal-runtime"
rm -rf "$metal_runtime"
mkdir -p "$metal_runtime"
cp -R "$metal_bundle"/. "$metal_runtime"/
ln -sfn HighNet "$app/Contents/MacOS/highnet-tui"
ln -sfn HighNet "$app/Contents/MacOS/highnet-server"
# PyInstaller signs the app before the CLI symlinks are added. Re-sign the
# completed bundle so its sealed resource list includes both entry points.
/usr/bin/codesign --force --deep --sign - "$app"
# PyInstaller's ad-hoc signing rewrites Mach-O bytes, so finalize the embedded
# Metal hashes after nested code is signed, then seal the outer app only.
"$python_bin" "$src_root/macos/packaging/finalize-metal-manifest.py" "$metal_runtime"
/usr/bin/codesign --force --sign - "$app"
/usr/bin/codesign --verify --deep --strict "$app"
payload="$work/payload"
rm -rf "$payload"
mkdir -p "$payload/bin"
cp -R "$app" "$payload/HighNet.app"
ln -s ../HighNet.app/Contents/MacOS/highnet-tui "$payload/bin/highnet-tui"
ln -s ../HighNet.app/Contents/MacOS/highnet-server "$payload/bin/highnet-server"
cat >"$payload/bin/install-cli.sh" <<'EOF'
#!/bin/sh
set -eu
app="$(cd "$(dirname "$0")/.." && pwd)/HighNet.app"
if [ ! -d "$app" ] && [ -d /Applications/HighNet.app ]; then
  app=/Applications/HighNet.app
fi
if [ ! -x "$app/Contents/MacOS/HighNet" ]; then
  echo "Move HighNet.app to /Applications or leave it next to this installer." >&2
  exit 1
fi
destination="${1:-$HOME/.local/bin}"
mkdir -p "$destination"
for name in highnet-tui highnet-server highnet-vm; do
  ln -sfn "$app/Contents/MacOS/$([ "$name" = highnet-vm ] && printf highnet-server || printf '%s' "$name")" "$destination/$name"
done
printf 'HighNet CLI links installed in %s\\n' "$destination"
EOF
chmod 0755 "$payload/bin/install-cli.sh"
cp "$src_root/macos/packaging/install-qemu.sh" "$payload/bin/install-qemu.sh"
chmod 0755 "$payload/bin/install-qemu.sh"
cp "$src_root/macos/README.md" "$payload/README-macOS.md"

archive="$dist/HighNet-macOS-$arch.zip"
archive_name="$(basename "$archive")"
rm -f "$archive"
(cd "$payload" && /usr/bin/zip -qry "$archive" HighNet.app bin README-macOS.md)
(
  cd "$dist"
  shasum -a 256 "$archive_name" >"$archive_name.sha256"
)

echo "Built and checksum-verified $archive"
(
  cd "$dist"
  shasum -a 256 -c "$archive_name.sha256"
)
"$app/Contents/MacOS/highnet-tui" --version
