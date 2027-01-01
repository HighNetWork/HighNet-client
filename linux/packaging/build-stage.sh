#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Linux package staging must run in Linux (use WSL2 or a Linux CI runner)." >&2
  exit 1
fi
if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "HighNet Linux packages currently support x86_64 only." >&2
  exit 1
fi

src_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
stage="${1:-$src_root/linux/build/stage}"
workspace_parent="${HIGHNET_SOURCE_WORKSPACE_PARENT:-$src_root/linux/build}"
mkdir -p "$workspace_parent"
workspace="$(mktemp -d "$workspace_parent/source-worktree.XXXXXX")"
trap 'rm -rf "$workspace"' EXIT
version="${HIGHNET_VERSION:-$(<"$src_root/VERSION")}"
[[ "$version" =~ ^[0-9A-Za-z.+~-]+$ ]] || { echo "Invalid HIGHNET_VERSION: $version" >&2; exit 1; }

command -v bun >/dev/null || { echo "bun is required to build the Linux TUI" >&2; exit 1; }
command -v npm >/dev/null || { echo "npm is required to build the frontend" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is required to package the backend" >&2; exit 1; }
node_major="$(node -p 'Number(process.versions.node.split(".")[0])')"
(( node_major >= 20 )) || { echo "Node.js 20 or newer is required to build the frontend" >&2; exit 1; }

mkdir -p "$workspace"
tar -C "$src_root" \
  --exclude='frontend/node_modules' --exclude='frontend/dist' \
  --exclude='frontend/.pytest_cache' --exclude='tui/node_modules' --exclude='tui/dist' \
  --exclude='tui/.pytest_cache' \
  --exclude='tui/THIRD_PARTY_NOTICES.md' -cf - frontend tui | tar -C "$workspace" -xf -

printf "export const TUI_VERSION = '%s'\\n" "$version" > "$workspace/tui/src/build-version.ts"

npm ci --prefix "$workspace/frontend"
npm --prefix "$workspace/frontend" run build
(cd "$workspace/tui" && bun install --frozen-lockfile && bun run test && bun run scripts/generate-notices.ts && bun run build:linux)

rm -rf "$stage"
install -d "$stage/opt/highnet/linux/highnet_linux" \
  "$stage/opt/highnet/llama-runtime" \
  "$stage/opt/highnet/guest-tools" \
  "$stage/opt/highnet/frontend" "$stage/usr/bin" \
  "$stage/usr/share/applications" "$stage/usr/share/doc/highnet" \
  "$stage/etc/highnet"
llama_cache="${HIGHNET_LLAMA_CACHE_DIR:-$src_root/linux/build/llama-runtime-cache}"
python3 "$src_root/linux/packaging/bundle-llama-runtime.py" "$stage" "$llama_cache"
lupine_server="${HIGHNET_LUPINE_SERVER:-$src_root/linux/packaging/assets/lupine_driver_server}"
lupine_license="${HIGHNET_LUPINE_LICENSE:-$src_root/linux/packaging/assets/LUPINE-LICENSE}"
if [[ -x "$lupine_server" ]]; then
  if [[ -f "$lupine_license" ]]; then
    python3 "$src_root/linux/packaging/bundle-lupine-runtime.py" "$stage" "$lupine_server" "$lupine_license"
  else
    python3 "$src_root/linux/packaging/bundle-lupine-runtime.py" "$stage" "$lupine_server"
  fi
else
  echo "Linux LUPINE server not staged; package will include llama.cpp GPU backends only." >&2
fi
cp "$src_root"/linux/highnet_linux/*.py "$stage/opt/highnet/linux/highnet_linux/"
cp "$src_root/device_identity.py" "$stage/opt/highnet/"
install -m 0644 "$src_root/guest-tools/lupine-client-pr615-cuda-11.8.0-ubuntu24.04-x86_64.zip" "$stage/opt/highnet/guest-tools/"
install -m 0755 "$src_root/guest-tools/install-lupine-client.sh" "$stage/opt/highnet/guest-tools/"
install -m 0755 "$src_root/guest-tools/lupine_cuda_smoke.py" "$stage/opt/highnet/guest-tools/"
cp -a "$workspace/frontend/dist/." "$stage/opt/highnet/frontend/"
install -m 0755 "$workspace/tui/dist/highnet-tui-linux-x64" "$stage/opt/highnet/highnet-tui-runtime"
install -m 0644 "$src_root/linux/README.md" "$stage/usr/share/doc/highnet/README.linux.md"
install -m 0644 "$workspace/tui/THIRD_PARTY_NOTICES.md" "$stage/usr/share/doc/highnet/THIRD_PARTY_NOTICES.md"
install -m 0644 "$src_root/linux/packaging/highnet.env.example" "$stage/etc/highnet/highnet.env.example"
cat >"$stage/usr/bin/highnet-gui" <<'EOF'
#!/bin/sh
if [ -r /etc/highnet/highnet.env ]; then
  set -a
  . /etc/highnet/highnet.env
  set +a
fi
export PYTHONPATH="/opt/highnet/linux:/opt/highnet${PYTHONPATH:+:$PYTHONPATH}"
export HIGHNET_FRONTEND_DIR="/opt/highnet/frontend"
exec /usr/bin/python3 -m highnet_linux --open-browser "$@"
EOF
cat >"$stage/usr/bin/highnet-vm" <<'EOF'
#!/bin/sh
if [ -r /etc/highnet/highnet.env ]; then
  set -a
  . /etc/highnet/highnet.env
  set +a
fi
export PYTHONPATH="/opt/highnet/linux:/opt/highnet${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m highnet_linux "$@"
EOF
cat >"$stage/usr/bin/highnet-tui" <<'EOF'
#!/bin/sh
if [ -r /etc/highnet/highnet.env ]; then
  set -a
  . /etc/highnet/highnet.env
  set +a
fi
export PYTHONPATH="/opt/highnet/linux:/opt/highnet${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m highnet_linux.tui_launcher "$@"
EOF
chmod 0755 "$stage/usr/bin/highnet-gui" "$stage/usr/bin/highnet-vm" "$stage/usr/bin/highnet-tui"
cat >"$stage/usr/share/applications/highnet.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=HighNet
Comment=Manage the HighNet Linux virtual machine
Exec=/usr/bin/highnet-gui
Icon=utilities-terminal
Terminal=false
Categories=Network;System;
EOF
