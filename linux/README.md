# HighNet for Linux

This is the Linux-only packaging and launcher layer. It deliberately lives
outside the Windows launcher and packaging path. The DEB and RPM packages reuse
the existing React frontend and OpenTUI TUI, but use the host's QEMU installation
instead of shipping Windows QEMU binaries.

The GUI is the existing frontend served locally and opened in the user's default
browser from the desktop launcher. This avoids adding a second Linux webview
stack while preserving the existing screens and client behavior.

## Runtime requirements

- x86_64 Linux with QEMU (`qemu-system-x86` and `qemu-img`) installed
- `/dev/kvm` access is recommended; the launcher reports when software
  emulation will be used
- configured access to HighNet network services for device authorization,
  verified QCOW2 download and encrypted guest unlock; the image defaults to
  `~/.local/share/highnet/compute.qcow2`

## Validation status

The current local QA baseline is x86_64 Ubuntu 24.04 and Fedora 45. Package
build/install and backend checks have been exercised in WSL2 and disposable
containers. This is not yet a public support matrix: desktop-session behavior,
full guest boot, target-host KVM/GPU compatibility and other distro versions
remain unverified. Check the release notes for the exact support matrix before
deploying.

GPU sharing bundles the upstream llama.cpp `ggml-rpc-server` for Linux x86_64,
with CUDA 12.8 and Vulkan backends, plus the source-built LUPINE PR #615 CUDA
11.8 server. NVIDIA kernel drivers and the host Vulkan ICD/driver are not
bundled. Both RPC backends bind only to host loopback; QEMU SLIRP `guestfwd`
forwards only the selected backend to guest endpoint `10.0.2.100:50052`
(llama.cpp) or `10.0.2.100:14833` (LUPINE).

## Build

Run the build scripts in a Debian-family or Fedora-family Linux environment.
They build the TUI with Bun for Linux and package the Python backend, frontend
and desktop launcher. When the user enables autostart, the backend writes a
per-user systemd unit under `$XDG_CONFIG_HOME/systemd/user` (or
`~/.config/systemd/user`); the unit is not a system-wide package file.

```sh
bash linux/packaging/build-deb.sh
bash linux/packaging/build-rpm.sh
```

Build on a Debian-family host for DEB or a Fedora-family host with `rpm-build`
for RPM. Both scripts require Python 3.10+, Node.js 20+, npm and Bun,
build the frontend from source, run the TUI unit tests, and compile `highnet-tui`
as a native Linux x86_64 executable. Flask and cryptography are installed from
the target distribution's Python packages (`python3-flask` and
`python3-cryptography`) so their native C extensions match the system Python ABI.
The package manager installs these runtime dependencies with HighNet. The
current CI build toolchain is Node.js 22 and Bun 1.5.0; use matching versions
for release-equivalent local artifacts.

Package builds fetch roughly 862 MB of pinned upstream llama.cpp archives on
the first run (cached under `linux/build/llama-runtime-cache`) and bundle the
extracted CUDA/Vulkan RPC runtimes into both package formats. Allow additional
free disk space for the cache, staged tree and final artifact.

## Windows development with WSL2

Build and run Linux tests inside a WSL2 Linux filesystem, not under `/mnt/c` or
`/mnt/d`. Keep the Windows checkout as the editor/source copy and sync it into a
separate WSL workspace. From the WSL shell, adjust `SOURCE` to the mounted
Windows checkout and copy source without the large VM images, package outputs,
runtime cache, local credential file or dependency trees. From PowerShell first
confirm the distro uses WSL version 2 with `wsl --list --verbose`. In WSL, check
the distro, architecture, tool versions and free space with:

```sh
cat /etc/os-release
uname -srm
python3 --version
node --version
npm --version
bun --version
command -v dpkg-deb || command -v rpmbuild
df -h "$HOME"
```

Then copy:

```sh
SOURCE=/mnt/d/highnet-server
mkdir -p "$HOME/src/highnet"
tar -C "$SOURCE" \
  --exclude=.git --exclude=linux/build --exclude=linux/dist \
  --exclude=build --exclude=.pytest_cache --exclude='**/.pytest_cache' \
  --exclude=.env --exclude='.env.*' \
  --exclude=frontend/node_modules --exclude=frontend/dist \
  --exclude=tui/node_modules --exclude=tui/dist \
  --exclude=dist-single --exclude=llama-runtime --exclude=lupine-runtime \
  --exclude=.highnet_ui_preferences.json --exclude=.highnet_vm_profile.json \
  --exclude='*.qcow2' \
  --exclude='**/__pycache__' --exclude='**/*.pyc' \
  -cf - . | tar -C "$HOME/src/highnet" -xf -
cd "$HOME/src/highnet"
```

This copy intentionally does not delete anything from the WSL workspace. If a
Windows file was deleted, remove its WSL copy only after checking it is not a
Linux build artifact or user data. Keep build outputs under `linux/build` and
`linux/dist` in WSL.

On Ubuntu/Debian install Python, Node/npm, Bun and `dpkg-deb`, then run:

```sh
python3 -m venv .venv-linux
. .venv-linux/bin/activate
python -m pip install -r requirements-linux.txt pytest
python -m pytest -p no:cacheprovider -q tests/test_linux_backend.py tests/test_linux_image_download.py
bash linux/packaging/build-deb.sh
dpkg-deb --info linux/dist/highnet_*_amd64.deb
dpkg-deb --contents linux/dist/highnet_*_amd64.deb
```

On Fedora install the matching Python/Node/npm/Bun toolchain and `rpm-build`,
then run:

```sh
python3 -m venv .venv-linux
. .venv-linux/bin/activate
python -m pip install -r requirements-linux.txt pytest
python -m pytest -p no:cacheprovider -q tests/test_linux_backend.py tests/test_linux_image_download.py
bash linux/packaging/build-rpm.sh
rpm -qip linux/dist/highnet-*.x86_64.rpm
rpm -qpl linux/dist/highnet-*.x86_64.rpm
```

The globs above assume one package version in `linux/dist`; use the exact
filename printed by the build script if multiple versions are present. WSL2 is
useful for unit tests, package builds and host GPU probing, but is not a
substitute for a target Linux desktop session or guest VM E2E.

## Install and configure

Install the matching package with `apt` or `dnf`. Configure the client's trusted
network connection using the system environment file:

```sh
sudo install -D -m 0644 /etc/highnet/highnet.env.example /etc/highnet/highnet.env
sudoedit /etc/highnet/highnet.env
```

Set `HIGHNET_NODE_API_URL` and `HIGHNET_DEVICE_CA_SHA256` using values supplied
through a trusted HighNet operator channel. Remote connections must use HTTPS.
The client verifies the VM image before use. If first-use authorization is
required, supply the one-time token only in the launching shell; do not save it
in the persistent environment file:

```sh
HIGHNET_DEVICE_ENROLLMENT_TOKEN='one-time-token' highnet-gui
```

Launch **HighNet** from the desktop menu or run `highnet-gui`. Run `highnet-tui`
in a terminal. KVM is used when the current user can access `/dev/kvm`; otherwise
the launcher uses slower software emulation. Add the user to the distribution's
KVM group and log in again to enable KVM.

For GPU sharing, install a supported NVIDIA driver (CUDA) or Vulkan driver/ICD
for the host GPU. HighNet probes the bundled backends. `auto` prefers LUPINE
for compatible NVIDIA GPUs, then falls back to llama.cpp, which chooses CUDA
first and Vulkan second. Both runtimes are included in the installed package
and managed with the VM lifecycle.

Linux LUPINE is also supported and bundled as a source-built PR #615 Linux host
server. To rebuild that asset from the pinned source tree and CUDA 11.8 toolkit,
run `bash linux/packaging/build-lupine-linux.sh <source-dir> <cuda-toolkit-root>`;
the build applies a loopback-only listener patch for QEMU guestfwd. The
matching PR #615 Linux guest client is required; the newer v2.3.6 client is
wire-incompatible. Its verified client archive and installer are bundled at
`/opt/highnet/guest-tools` on the host. After the VM is running, copy the three
files into the guest over the loopback SSH forward and run the installer there:

```sh
scp -P 22222 /opt/highnet/guest-tools/{install-lupine-client.sh,lupine-client-pr615-cuda-11.8.0-ubuntu24.04-x86_64.zip,lupine_cuda_smoke.py} highnet@127.0.0.1:/tmp/
ssh -p 22222 highnet@127.0.0.1 'sudo env LUPINE_SERVER=10.0.2.100:14833 bash /tmp/install-lupine-client.sh'
```

`10.0.2.100:14833` is the Linux QEMU `guestfwd` endpoint. The profile defaults
to LUPINE, with llama.cpp available as the alternate backend; `auto` prefers
LUPINE and falls back to llama.cpp.

## Run from a checkout

Stage the pinned GPU runtime once before running the backend from source:

```sh
python3 linux/packaging/bundle-llama-runtime.py \
  linux/build/llama-runtime-stage linux/build/llama-runtime-cache
```

The backend automatically uses that staging runtime. The package build invokes
the same helper and includes the staged files in DEB/RPM.

```sh
PYTHONPATH="$PWD/linux:$PWD" HIGHNET_FRONTEND_DIR="$PWD/frontend/dist" \
  python3 -m highnet_linux --open-browser
```

The local GUI controller binds to `127.0.0.1:8765` only. `HIGHNET_DATA_DIR` and
`HIGHNET_QCOW2_PATH` can be set to change the user data and disk image paths.

Linux device keys use a private `0600` PEM file rather than Windows DPAPI. This
protects the key from other regular users but not root or a compromised account;
TPM/keyring-backed storage is future work. Linux targets x86_64 and does not
bundle QEMU or the large VM image. GPU sharing uses bundled llama.cpp
CUDA/Vulkan RPC and, for compatible NVIDIA hosts, the Linux LUPINE PR #615
backend with its matching guest client.
