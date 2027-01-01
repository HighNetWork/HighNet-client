#!/usr/bin/env python3
"""Restrict the Linux LUPINE host listener to loopback for QEMU guestfwd."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: patch-lupine-linux-bind.py <lupine-source-dir>", file=sys.stderr)
        return 2
    source = Path(sys.argv[1]) / "server.cpp"
    data = source.read_bytes()
    old = b"servaddr.sin_addr.s_addr = INADDR_ANY;"
    new = b"// QEMU SLIRP guestfwd exposes this listener only to the VM.\n  servaddr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);"
    if b"servaddr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);" in data:
        print("LUPINE Linux listener is already restricted to loopback.")
        return 0
    if data.count(old) != 1:
        raise RuntimeError(f"Expected exactly one upstream INADDR_ANY listener in {source}")
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    new = new.replace(b"\n", newline)
    source.write_bytes(data.replace(old, new))
    print(f"Patched {source} to bind only to 127.0.0.1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
