"""Native Windows lifecycle manager for HighNet's bundled LUPINE PR #615 server."""

from __future__ import annotations

import hashlib
import csv
import io
import os
import socket
import subprocess
import sys
import time
from pathlib import Path


LUPINE_VERSION = "pr615-a619857-windows-vmm"
LUPINE_PORT = 14833
LUPINE_GUEST_HOST = "10.0.2.2"
LUPINE_GUEST_IP = "10.0.2.15"
LUPINE_SOURCE_COMMIT = "a619857296df510f8f9055b8e1705339c81646f7"
_GPU_METRICS_CACHE = {"at": 0.0, "devices": []}

# This is the tested Windows-native build based on PR #615. The PR's fixed VA
# hint is rejected by this host's Pascal driver, so the bundled binary includes
# the documented dynamic-window adaptation in docs/lupine.md.
_SERVER_CUDA_11_8 = {
    "cuda": "11.8.0",
    "toolkit_version": "11.8.89",
    "source_commit": LUPINE_SOURCE_COMMIT,
    "relative_path": "lupine-runtime/windows-cuda-11.8.0-pr615-x86_64/lupine_driver_server.exe",
    "exe_sha256": "0931c919dafc95260f8270c6b9c2ab2e6f7f4ce0769c5ce5492c9fd419cc4203",
}

_CLIENT_PR615_CUDA_11_8_UBUNTU_24_04 = {
    "source_commit": LUPINE_SOURCE_COMMIT,
    "relative_path": "guest-tools/lupine-client-pr615-cuda-11.8.0-ubuntu24.04-x86_64.zip",
    "sha256": "1836696bb7306ade1947fff1ad6a37bbafab14da2768929a11c7f5ded0b76921",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def host_gpu_info() -> tuple[list[str], list[dict[str, str]]]:
    """Return physical NVIDIA devices using the installed Windows driver."""
    command = [
        "nvidia-smi",
        "--query-gpu=index,name,driver_version,compute_cap,memory.total",
        "--format=csv,noheader,nounits",
    ]
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"Could not query the NVIDIA driver: {exc}") from None
    if completed.returncode != 0:
        raise RuntimeError("nvidia-smi could not query a compatible NVIDIA GPU.")

    devices = []
    for line in completed.stdout.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != 5:
            continue
        index, name, driver, compute_cap, memory_mib = fields
        devices.append({
            "index": index,
            "name": name,
            "driver_version": driver,
            "compute_cap": compute_cap,
            "memory_mib": memory_mib,
        })
    if not devices:
        raise RuntimeError("No NVIDIA GPU was found on the Windows host.")
    return [device["name"] for device in devices], devices


def query_host_gpu_metrics(cache_seconds: float = 1.0) -> list[dict[str, object]]:
    """Query physical host GPU load and VRAM without WMI or extra packages."""
    now = time.monotonic()
    if now - _GPU_METRICS_CACHE["at"] < cache_seconds:
        return list(_GPU_METRICS_CACHE["devices"])
    command = [
        "nvidia-smi",
        "--query-gpu=name,driver_version,compute_cap,memory.total,memory.used,utilization.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return []
    devices = []
    if completed.returncode == 0:
        for fields in csv.reader(io.StringIO(completed.stdout)):
            if len(fields) != 6:
                continue
            name, driver, capability, total, used, utilization = [item.strip() for item in fields]
            try:
                devices.append({
                    "name": name,
                    "driver_version": driver,
                    "compute_cap": capability,
                    "memory_total_mib": int(total),
                    "memory_used_mib": int(used),
                    "utilization_percent": int(utilization),
                })
            except ValueError:
                continue
    _GPU_METRICS_CACHE["at"] = now
    _GPU_METRICS_CACHE["devices"] = devices
    return list(devices)


def count_client_connections(server_pid: int, port: int = LUPINE_PORT) -> int:
    """Count established LUPINE TCP client sessions owned by the server process."""
    if os.name != "nt":
        return 0
    command = (
        f"$c=Get-NetTCPConnection -State Established -LocalPort {int(port)} "
        f"-OwningProcess {int(server_pid)} -ErrorAction SilentlyContinue; "
        "if($c){@($c).Count}else{0}"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return max(0, int((completed.stdout or "0").strip())) if completed.returncode == 0 else 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def select_server_build(devices: list[dict[str, str]]) -> dict[str, str]:
    """Select the bundled native server build compatible with the host GPU/driver."""
    for device in devices:
        try:
            capability = float(device["compute_cap"])
            driver_major, driver_minor = (int(part) for part in device["driver_version"].split(".")[:2])
        except (KeyError, ValueError):
            raise RuntimeError("Could not determine NVIDIA compute capability or driver version.") from None
        if capability < 3.5:
            raise RuntimeError(
                f"NVIDIA {device['name']} (compute {device['compute_cap']}) is too old for LUPINE CUDA RPC."
            )
        # CUDA 11.8 covers Pascal (including the GTX 1050 Ti) and is compatible
        # with the currently installed 560-series driver. Newer architectures
        # need a correspondingly newer server toolkit and host driver.
        if capability > 9.0:
            raise RuntimeError(
                f"NVIDIA {device['name']} (compute {device['compute_cap']}) needs a newer LUPINE server build than the configured CUDA 11.8 build."
            )
        if (driver_major, driver_minor) < (522, 6):
            raise RuntimeError(
                f"NVIDIA driver {device['driver_version']} is too old for the LUPINE CUDA 11.8 server; update the driver to 522.06 or newer."
            )
    return _SERVER_CUDA_11_8


def partition_server_devices(devices: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Split GPUs usable by the pinned LUPINE build from unsupported adapters."""
    compatible = []
    excluded = []
    for device in devices:
        try:
            select_server_build([device])
        except RuntimeError as exc:
            excluded.append({**device, "reason": str(exc)})
        else:
            compatible.append(device)
    return compatible, excluded


def gpu_compatibility_report() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return per-device LUPINE eligibility and actionable exclusion reasons."""
    _names, devices = host_gpu_info()
    return partition_server_devices(devices)


def _bundle_root(bundle_dir: str | os.PathLike[str] | None = None) -> Path:
    if bundle_dir:
        return Path(bundle_dir)
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def ensure_server_binary(bundle_dir: str | os.PathLike[str] | None = None) -> tuple[Path, dict[str, str], list[str]]:
    if os.name != "nt":
        raise RuntimeError("The bundled LUPINE server integration currently targets Windows hosts.")
    usable, excluded = gpu_compatibility_report()
    if not usable:
        reasons = "; ".join(item["reason"] for item in excluded)
        raise RuntimeError("No NVIDIA GPU is compatible with the bundled LUPINE server." + (f" {reasons}" if reasons else ""))
    build = select_server_build([usable[0]])
    relative = Path(build["relative_path"])
    exe_path = _bundle_root(bundle_dir) / relative
    if not exe_path.is_file():
        raise RuntimeError(
            "The tested PR #615 LUPINE Server is missing from the application bundle: "
            f"{exe_path}. Rebuild/package start_vm with the lupine-runtime asset."
        )
    actual = _sha256_file(exe_path)
    if actual.lower() != build["exe_sha256"].lower():
        raise RuntimeError(
            "Bundled PR #615 LUPINE Server failed its pinned SHA-256 check "
            f"(expected {build['exe_sha256']}, got {actual})."
        )
    return exe_path, build, [device["name"] for device in usable]


def _ensure_firewall_rule(server_path: Path, port: int = LUPINE_PORT) -> None:
    """Permit only the QEMU SLIRP guest and loopback to reach LUPINE."""
    if os.name != "nt":
        return
    display_name = f"HighNet LUPINE QEMU guest TCP {port}"
    escaped_program = str(server_path).replace("'", "''")
    escaped_rule = display_name.replace("'", "''")
    command = (
        f"$name='{escaped_rule}'; "
        f"$remote=@('{LUPINE_GUEST_IP}','127.0.0.1'); "
        "if(-not (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue)){"
        f"New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort {port} "
        f"-Program '{escaped_program}' -RemoteAddress $remote -Profile Any | Out-Null}}; "
        "Write-Output 'LUPINE_FIREWALL_OK'"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0 or "LUPINE_FIREWALL_OK" not in completed.stdout:
        raise RuntimeError(
            "Could not add the loopback/QEMU-only LUPINE firewall rule: "
            + (completed.stderr or completed.stdout).strip()
        )


def start_server(port: int = LUPINE_PORT, bundle_dir: str | os.PathLike[str] | None = None):
    """Verify and start the bundled native Windows PR #615 LUPINE Server."""
    server_path, build, devices = ensure_server_binary(bundle_dir)
    usable, _excluded = gpu_compatibility_report()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            raise RuntimeError(f"LUPINE port {port} is already occupied.")
    except OSError:
        pass
    _ensure_firewall_rule(server_path, port)

    log_dir = server_path.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "lupine-server.log"
    environment = os.environ.copy()
    environment["LUPINE_PORT"] = str(port)
    environment.pop("LUPINE_SERVER", None)
    # CUDA_VISIBLE_DEVICES prevents unsupported secondary adapters from
    # invalidating the LUPINE session or being exposed to its guest client.
    environment["CUDA_VISIBLE_DEVICES"] = ",".join(
        str(device.get("index", index)) for index, device in enumerate(usable)
    )
    output = log_file.open("ab")
    try:
        process = subprocess.Popen(
            [str(server_path)],
            cwd=str(server_path.parent),
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            close_fds=True,
        )
    finally:
        output.close()

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = ""
            try:
                tail = "\n".join(log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-20:])
            except OSError:
                pass
            raise RuntimeError(f"LUPINE Server exited during startup ({process.returncode}). {tail}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return process, f"LUPINE {LUPINE_VERSION} CUDA {build['cuda']}", devices
        except OSError:
            time.sleep(0.2)
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)
    raise RuntimeError(f"LUPINE Server did not listen on TCP/{port} within 30 seconds.")


def stop_server(process, timeout: int = 8) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


def guest_client_manifest() -> dict[str, str]:
    return dict(_CLIENT_PR615_CUDA_11_8_UBUNTU_24_04)
