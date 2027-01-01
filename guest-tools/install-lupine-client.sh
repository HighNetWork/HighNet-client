#!/usr/bin/env bash
set -euo pipefail

# Run inside the Linux x86_64 Ubuntu 24.04 guest as root. The matching client
# was built from the same PR #615 source archive as the bundled Windows server.
version="pr615-a619857"
expected_sha256="1836696bb7306ade1947fff1ad6a37bbafab14da2768929a11c7f5ded0b76921"
server="${LUPINE_SERVER:-10.0.2.2:14833}"
dest="/opt/lupine/pr615/lib"
install_root="/opt/lupine/pr615"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
client_zip="${LUPINE_CLIENT_ZIP:-$script_dir/lupine-client-pr615-cuda-11.8.0-ubuntu24.04-x86_64.zip}"

if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "LUPINE client requires Linux x86_64; found $(uname -m)." >&2
  exit 2
fi
if [[ "$(getconf GNU_LIBC_VERSION | awk '{print $2}')" < "2.28" ]]; then
  echo "LUPINE client requires glibc 2.28 or newer." >&2
  exit 2
fi
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run this installer as root (sudo)." >&2
  exit 2
fi

if [[ ! -f "$client_zip" ]]; then
  echo "Matching LUPINE PR #615 client archive not found: $client_zip" >&2
  echo "Copy the packaged zip next to this installer or set LUPINE_CLIENT_ZIP." >&2
  exit 3
fi
cp "$client_zip" "$tmp/client.zip"
python3 - "$tmp/client.zip" "$expected_sha256" <<'PY'
import hashlib
import sys

path, expected = sys.argv[1:]
digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
if digest != expected:
    raise SystemExit(f"LUPINE client SHA-256 mismatch: expected {expected}, got {digest}")
PY

python3 - "$tmp/client.zip" "$tmp/unpacked" <<'PY'
import pathlib
import sys
import zipfile

archive = pathlib.Path(sys.argv[1])
destination = pathlib.Path(sys.argv[2])
required = {"libcuda.so.1"}
allowed = required | {
    "libcuda.so",
    "libnvidia-ml.so.1",
    "libnvidia-ml.so",
    "libnghttp2.so.14",
    "libssl.so.3",
    "libcrypto.so.3",
    "BUILDINFO.txt",
    "LUPINE-LICENSE.txt",
    "OPENSSL-LICENSE.txt",
    "NGHTTP2-LICENSE.txt",
    "THIRD_PARTY_NOTICES.txt",
}
destination.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(archive) as zf:
    members = {}
    for member in zf.infolist():
        path = pathlib.PurePosixPath(member.filename)
        if path.is_absolute() or ".." in path.parts:
            raise SystemExit(f"Unsafe path in LUPINE client archive: {member.filename}")
        name = path.name
        if name in allowed and not member.is_dir():
            members[name] = member
    missing = required - set(members)
    if missing:
        raise SystemExit(f"LUPINE client is missing required libraries: {sorted(missing)}")
    for name, member in members.items():
        (destination / name).write_bytes(zf.read(member))
PY

install -d -m 0755 "$dest"
install -m 0755 "$tmp/unpacked"/* "$dest/"
if [[ -f "$(dirname "$0")/lupine_cuda_smoke.py" ]]; then
  install -d -m 0755 "$install_root"
  install -m 0755 "$(dirname "$0")/lupine_cuda_smoke.py" "$install_root/lupine_cuda_smoke.py"
fi
install -d -m 0755 /etc/lupine /etc/profile.d
cat > /etc/lupine/lupine.env <<EOF
LUPINE_SERVER=$server
LD_LIBRARY_PATH=$dest:/opt/lupine/lib
EOF
chmod 0644 /etc/lupine/lupine.env
printf 'export LUPINE_SERVER="%s"\n' "$server" > /etc/profile.d/highnet-lupine.sh
cat >> /etc/profile.d/highnet-lupine.sh <<'EOF'
export LD_LIBRARY_PATH="/opt/lupine/pr615/lib:/opt/lupine/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
EOF
chmod 0644 /etc/profile.d/highnet-lupine.sh
cat > /usr/local/bin/lupine-run <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
set -a
source /etc/lupine/lupine.env
set +a
exec "$@"
EOF
chmod 0755 /usr/local/bin/lupine-run

echo "Installed verified LUPINE $version CUDA 11.8 client in $dest (existing client preserved)."
echo "Login shells receive LUPINE_SERVER and LD_LIBRARY_PATH from /etc/profile.d."
echo "Launch a CUDA app as: lupine-run <application> [args...]"
echo "For a systemd unit, add: EnvironmentFile=/etc/lupine/lupine.env"
if [[ -f "$install_root/lupine_cuda_smoke.py" ]]; then
  echo "Diagnostic: lupine-run python3 $install_root/lupine_cuda_smoke.py"
fi
