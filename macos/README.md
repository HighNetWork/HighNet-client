# HighNet for macOS

The macOS package contains a native HighNet GUI app, the `highnet-tui`
terminal interface, and a relocatable QEMU runtime with its non-system dynamic
libraries. The GUI serves the frontend on loopback; the local management API
is not exposed to the network.

## Supported hosts and requirements

- macOS 13.3 or later, x86_64 (Intel) or arm64 (Apple Silicon)
- Internet access to the configured HighNet network services

QEMU is included in HighNet.app; users do not need Homebrew, MacPorts, or a
separate QEMU installation. Device identity and certificate enrollment happen
automatically on first use and remain on the Mac. No enrollment token or API
key is required. Intel hosts use QEMU HVF acceleration when available; Apple
Silicon hosts run this x86_64 guest with QEMU TCG software emulation.

GPU sharing uses the llama.cpp b13070 RPC backend built natively for Metal
on each Mac architecture. HighNet only advertises Metal when the packaged RPC
server detects a usable Metal device; otherwise the base VM starts without GPU
sharing. The first Metal probe may compile embedded shaders into the per-user
llama.cpp cache and can take tens of seconds. The RPC listener stays on
127.0.0.1 and is forwarded only to the guest with QEMU SLIRP guestfwd.

## Install and configure

1. Unzip the release archive and move `HighNet.app` to `/Applications`.
2. In Terminal, run `bin/install-cli.sh` (or pass a different destination such
   as `~/bin`). Add that destination to `PATH` if needed.
3. Open HighNet from Finder, or run `highnet-tui` from Terminal. Normal use
   requires no API or enrollment configuration. A private deployment may
   optionally set `HIGHNET_NODE_API_URL` in the user's `highnet.env` file.

The first VM start downloads the authorized QCOW2 image into
`~/Library/Application Support/HighNet`. That image and all device identity
data remain on the host and are never included in the release package.

## Build and validate

The release build needs Python 3.12+, Node.js 20+, npm, Bun 1.5+, CMake, Ninja,
Meson, and PyInstaller (installed into a temporary build virtual environment
by the script). Run:

```sh
bash macos/packaging/build-release.sh
```

The architecture-specific ZIP and its SHA-256 sidecar are written to
`macos/dist/`. The package is unsigned and not notarized; macOS may require you
to Control-click the app and choose Open on first launch. Verify the SHA-256
before opening it.
