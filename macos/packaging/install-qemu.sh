#!/bin/sh
set -eu

if command -v qemu-system-x86_64 >/dev/null 2>&1 && command -v qemu-img >/dev/null 2>&1; then
  echo "QEMU runtime already available."
  exit 0
fi

if ! command -v port >/dev/null 2>&1; then
  cat >&2 <<'EOF'
QEMU is missing. To avoid compiling QEMU and its dependencies, install the
official MacPorts package manager first, then run this helper again. It uses
MacPorts binary-only mode and will stop rather than build from source if an
archive is unavailable for this Mac.
https://www.macports.org/install.php
EOF
  exit 1
fi

echo "Installing QEMU from MacPorts binary archives only (administrator authorization required)…"
sudo port -b install qemu

if ! command -v qemu-system-x86_64 >/dev/null 2>&1 || ! command -v qemu-img >/dev/null 2>&1; then
  echo "MacPorts finished, but qemu-system-x86_64 and/or qemu-img are still not on PATH." >&2
  echo "Open a new Terminal after installing MacPorts, then run this helper again." >&2
  exit 1
fi

qemu-system-x86_64 --version
qemu-img --version
