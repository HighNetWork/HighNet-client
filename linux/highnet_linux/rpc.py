"""Bundled Linux llama.cpp RPC runtime selection and process lifecycle."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

RPC_HOST = "127.0.0.1"
RPC_PORT = 50052
LUPINE_PORT = 14833
GUEST_RPC_HOST = "10.0.2.100"
BACKEND_ORDER = ("lupine", "cuda", "vulkan")
_metal_probe_lock = threading.Lock()
_metal_probe_at = 0.0
_metal_probe_cache: dict | None = None


def runtime_root() -> Path:
    configured = os.environ.get("HIGHNET_LLAMA_RUNTIME_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    # Installed layout: /opt/highnet/linux/highnet_linux/rpc.py and
    # /opt/highnet/llama-runtime. The environment override is for tests/dev.
    app_root = Path(__file__).resolve().parents[2]
    packaged = app_root / "llama-runtime"
    try:
        host = json.loads((packaged / "MANIFEST.json").read_text(encoding="utf-8")).get("host")
    except (OSError, ValueError, AttributeError):
        host = None
    if host == {"os": "linux", "architecture": "x86_64"}:
        return packaged
    # Source checkout can use the generated staging tree after running the
    # documented bundle-llama-runtime.py helper.
    staged = app_root / "linux" / "build" / "llama-runtime-stage" / "opt" / "highnet" / "llama-runtime"
    if (staged / "MANIFEST.json").is_file():
        return staged
    return packaged


def metal_runtime_root() -> Path:
    configured = os.environ.get("HIGHNET_METAL_RUNTIME_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    app_root = Path(__file__).resolve().parents[2]
    candidates = (
        app_root / "metal-runtime",
        app_root / "Frameworks" / "metal-runtime",
        app_root / "Resources" / "metal-runtime",
    )
    return next((root for root in candidates if (root / "MANIFEST.json").is_file()), candidates[0])


def _probe_metal() -> dict:
    report = {"name": "Metal", "state": "unavailable", "devices": [], "reason": None, "diagnostics": []}
    if sys.platform != "darwin":
        report["reason"] = "The Metal RPC runtime is only available on macOS."
        return report
    root = metal_runtime_root()
    try:
        manifest = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report["reason"] = f"Bundled macOS Metal RPC runtime is unavailable: {exc}"
        return report
    expected_host = {"os": "darwin", "architecture": platform.machine()}
    if manifest.get("schema_version") != 1 or manifest.get("host") != expected_host or manifest.get("release") != "b13070":
        report["reason"] = "Bundled Metal RPC runtime has an unsupported host or llama.cpp version."
        return report
    executable = manifest.get("server_executable", {})
    relative = executable.get("relative_path")
    expected_hash = executable.get("sha256")
    if not isinstance(relative, str) or not isinstance(expected_hash, str):
        report["reason"] = "Bundled Metal RPC manifest is incomplete."
        return report
    server = (root / relative).resolve()
    if root.resolve() not in server.parents or not server.is_file() or not os.access(server, os.X_OK):
        report["reason"] = "Bundled Metal RPC server is missing or not executable."
        return report
    try:
        actual_hash = _sha256_file(server)
    except OSError as exc:
        report["reason"] = f"Could not read the bundled Metal RPC server: {exc}"
        return report
    if not hmac.compare_digest(actual_hash.lower(), expected_hash.lower()):
        report["reason"] = "Bundled Metal RPC server failed its pinned SHA-256 check."
        return report
    libraries = manifest.get("libraries")
    if not isinstance(libraries, list) or not libraries:
        report["reason"] = "Bundled Metal RPC runtime has no library manifest."
        return report
    for entry in libraries:
        if not isinstance(entry, dict) or not isinstance(entry.get("relative_path"), str) or not isinstance(entry.get("sha256"), str):
            report["reason"] = "Bundled Metal RPC library manifest is incomplete."
            return report
        library = (root / entry["relative_path"]).resolve()
        if root.resolve() not in library.parents or not library.is_file():
            report["reason"] = f"Bundled Metal RPC library is missing: {entry['relative_path']}"
            return report
        if not hmac.compare_digest(_sha256_file(library).lower(), entry["sha256"].lower()):
            report["reason"] = f"Bundled Metal RPC library failed its SHA-256 check: {entry['relative_path']}"
            return report
    report["runtime"] = "llama.cpp b13070 / Metal"
    try:
        completed = subprocess.run(
            [str(server), "--device", "HIGHNET_DEVICE_PROBE_INVALID", "--port", str(RPC_PORT)],
            cwd=server.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", timeout=180, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        report["reason"] = f"Metal device probe failed: {exc}"
        return report
    output = completed.stdout or ""
    report["diagnostics"] = [line.strip() for line in output.splitlines() if line.strip()][-12:]
    devices = []
    pattern = r"(?m)^\s*(MTL\d+):\s*(.+?)\s+\(([\d,]+)\s+MiB,\s*([\d,]+)\s+MiB free\)\s*$"
    for match in re.finditer(pattern, output):
        devices.append({"index": match.group(1), "name": match.group(2).strip(), "memory_mib": int(match.group(3).replace(",", "")), "free_memory_mib": int(match.group(4).replace(",", ""))})
    if not devices:
        report["reason"] = "No usable Metal GPU was detected on this Mac."
        if "Metal" in output or "MTL" in output:
            report["diagnostics"] = [line.strip() for line in output.splitlines() if "Metal" in line or "MTL" in line or "No devices" in line][-8:]
        return report
    report.update(state="candidate", devices=devices, reason=None, server_path=str(server), backend_dir=str(server.parent), source_commit=manifest.get("source_commit"))
    return report


def lupine_runtime_root() -> Path:
    configured = os.environ.get("HIGHNET_LUPINE_RUNTIME_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    app_root = Path(__file__).resolve().parents[2]
    packaged = app_root / "lupine-runtime"
    if (packaged / "MANIFEST.json").is_file():
        return packaged
    staged = app_root / "linux" / "build" / "lupine-runtime-stage" / "opt" / "highnet" / "lupine-runtime"
    return staged if (staged / "MANIFEST.json").is_file() else packaged


def _read_manifest(root: Path) -> dict:
    path = root / "MANIFEST.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Bundled llama.cpp manifest is missing or invalid: {exc}") from None
    if manifest.get("schema_version") != 1 or manifest.get("host") != {"os": "linux", "architecture": "x86_64"}:
        raise RuntimeError("Bundled llama.cpp manifest has an unsupported schema or host target.")
    if not isinstance(manifest.get("backends"), dict) or not manifest.get("server_executable", {}).get("relative_path"):
        raise RuntimeError("Bundled llama.cpp manifest is incomplete.")
    return manifest


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_devices(backend: str, output: str) -> tuple[list[dict], str | None]:
    if backend == "cuda":
        count = re.search(r"ggml_cuda_init:\s*found\s+(\d+)\s+CUDA devices", output, re.IGNORECASE)
        matches = re.findall(r"Device\s+(\d+):\s*(.+?),\s*compute capability\s*([\d.]+)", output, re.IGNORECASE)
        if count is None:
            return [], "CUDA backend did not report device enumeration; check NVIDIA driver/runtime."
        if int(count.group(1)) < 1 or not matches:
            return [], "CUDA backend found no usable NVIDIA GPU devices."
        return [
            {"index": int(index), "name": name.strip(), "compute_capability": capability}
            for index, name, capability in matches
        ], None

    count = re.search(r"ggml_vulkan:\s*Found\s+(\d+)\s+Vulkan devices", output, re.IGNORECASE)
    matches = re.findall(r"ggml_vulkan:\s*(\d+)\s*=\s*(.+?)\s*\|", output, re.IGNORECASE)
    if count is None:
        if re.search(r"ggml_vulkan:\s*No devices found", output, re.IGNORECASE):
            return [], "Vulkan backend found no usable GPU devices; check the host Vulkan driver and ICD."
        return [], "Vulkan backend did not report device enumeration; check the GPU's Vulkan driver/runtime."
    if int(count.group(1)) < 1 or not matches:
        return [], "Vulkan backend found no usable GPU devices."
    return [{"index": int(index), "name": name.strip()} for index, name in matches], None


def _probe_backend(root: Path, manifest: dict, key: str) -> dict:
    entry = manifest["backends"].get(key)
    name = "CUDA" if key == "cuda" else "Vulkan"
    report = {"name": name, "state": "unavailable", "devices": [], "reason": None, "diagnostics": []}
    if not isinstance(entry, dict):
        report["reason"] = f"The bundled {name} backend is not configured."
        return report
    backend_dir = root / entry.get("directory", "")
    server = backend_dir / manifest["server_executable"]["relative_path"]
    report["runtime"] = entry.get("toolkit") or manifest.get("release")
    if not server.is_file() or not os.access(server, os.X_OK):
        report["reason"] = "Bundled RPC server is missing or not executable."
        return report
    expected_hash = entry.get("server_sha256")
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_hash):
        report["reason"] = "Bundled RPC server SHA-256 is missing from the manifest."
        return report
    try:
        actual_hash = _sha256_file(server)
    except OSError as exc:
        report["reason"] = f"Could not read the bundled RPC server: {exc}"
        return report
    if not hmac.compare_digest(actual_hash.lower(), expected_hash.lower()):
        report["reason"] = "The bundled RPC server failed its pinned SHA-256 check."
        report["diagnostics"] = [f"expected {expected_hash}", f"got {actual_hash}"]
        return report
    environment = {
        **os.environ,
        "LD_LIBRARY_PATH": str(backend_dir) + (":" + os.environ["LD_LIBRARY_PATH"] if os.environ.get("LD_LIBRARY_PATH") else ""),
    }
    try:
        completed = subprocess.run(
            [str(server), "--help"], cwd=backend_dir, env=environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        report["reason"] = f"{name} device probe failed: {exc}"
        return report
    output = completed.stdout or ""
    report["diagnostics"] = [
        line.strip() for line in output.splitlines()
        if re.search(r"error|failed|unable|not found|unsupported|vulkan|cuda", line, re.IGNORECASE)
    ][-6:]
    if re.search(r"GLIBC_[0-9.]+.*not found", output, re.IGNORECASE):
        required = re.search(r"GLIBC_([0-9.]+).*not found", output, re.IGNORECASE)
        version = required.group(1) if required else "a newer"
        report["reason"] = f"The bundled {name} runtime needs glibc {version} or newer on this distribution."
        return report
    devices, reason = _parse_devices(key, output)
    if completed.returncode != 0 and not devices:
        report["reason"] = reason or f"llama.cpp device probe exited with code {completed.returncode}."
        return report
    if not devices:
        report["reason"] = reason
        return report
    report.update(state="candidate", devices=devices, reason=None, server_path=str(server), backend_dir=str(backend_dir))
    return report


def _probe_lupine() -> dict:
    report = {"name": "LUPINE", "state": "unavailable", "devices": [], "excluded_devices": [], "reason": None, "diagnostics": []}
    root = lupine_runtime_root()
    try:
        manifest = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report["reason"] = f"Bundled Linux LUPINE runtime is unavailable: {exc}"
        return report
    if manifest.get("schema_version") != 1 or manifest.get("host") != {"os": "linux", "architecture": "x86_64"}:
        report["reason"] = "Bundled LUPINE manifest has an unsupported schema or host target."
        return report
    relative = manifest.get("server_executable", {}).get("relative_path")
    expected_hash = manifest.get("server_executable", {}).get("sha256")
    if not isinstance(relative, str) or not isinstance(expected_hash, str):
        report["reason"] = "Bundled LUPINE manifest is incomplete."
        return report
    server = root / relative
    if not server.is_file() or not os.access(server, os.X_OK):
        report["reason"] = "Bundled Linux LUPINE server is missing or not executable."
        return report
    actual_hash = _sha256_file(server)
    if not hmac.compare_digest(actual_hash.lower(), expected_hash.lower()):
        report["reason"] = "Bundled Linux LUPINE server failed its pinned SHA-256 check."
        return report
    try:
        completed = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,driver_version,compute_cap,memory.total", "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        report["reason"] = f"Could not query the NVIDIA driver for LUPINE: {exc}"
        return report
    if completed.returncode != 0:
        report["reason"] = "nvidia-smi could not query a compatible NVIDIA GPU for LUPINE."
        report["diagnostics"] = (completed.stdout or "").splitlines()[-4:]
        return report
    for line in completed.stdout.splitlines():
        fields = [item.strip() for item in line.split(",")]
        if len(fields) != 5:
            continue
        index, name, driver, capability, memory = fields
        try:
            major, minor = (int(value) for value in driver.split(".")[:2])
            compute = float(capability)
            details = {
                "index": int(index), "name": name, "driver_version": driver,
                "compute_capability": capability, "memory_mib": int(memory),
            }
            reason = None
            if compute < 3.5:
                reason = f"NVIDIA compute capability {capability} is below LUPINE's minimum 3.5."
            elif compute > 9.0:
                reason = f"NVIDIA compute capability {capability} needs a newer LUPINE server build."
            elif (major, minor) < (522, 6):
                reason = f"NVIDIA driver {driver} is below LUPINE's minimum 522.06."
            if reason:
                report["excluded_devices"].append({**details, "reason": reason})
            else:
                report["devices"].append(details)
        except (ValueError, TypeError):
            continue
    if report["devices"]:
        report.update(state="candidate", reason=None, server_path=str(server), runtime=manifest.get("release"))
    else:
        report["reason"] = "; ".join(item["reason"] for item in report["excluded_devices"]) or "No NVIDIA GPU passed the bundled LUPINE CUDA 11.8 compatibility checks (compute 3.5–9.0, driver 522.06+)."
    return report


def probe() -> dict:
    if sys.platform == "darwin":
        global _metal_probe_at, _metal_probe_cache
        with _metal_probe_lock:
            now = time.monotonic()
            if _metal_probe_cache is None or now - _metal_probe_at > 30:
                _metal_probe_cache = _probe_metal()
                _metal_probe_at = time.monotonic()
            metal = dict(_metal_probe_cache)
        backends = {"lupine": {"name": "LUPINE", "state": "unavailable", "devices": [], "reason": "LUPINE is not supported on macOS."}, "metal": metal}
        return {
            "state": metal["state"],
            "selected_backend": "METAL" if metal["state"] == "candidate" else None,
            "release": "b13070",
            "backends": backends,
        }
    backends = {"lupine": _probe_lupine()}
    try:
        root = runtime_root()
        manifest = _read_manifest(root)
    except RuntimeError as exc:
        reason = str(exc)
        backends.update({key: {"state": "unavailable", "reason": reason, "devices": []} for key in ("cuda", "vulkan")})
        release = None
    else:
        backends.update({key: _probe_backend(root, manifest, key) for key in ("cuda", "vulkan")})
        release = manifest.get("release")
    selected = next((key for key in BACKEND_ORDER if backends[key]["state"] == "candidate"), None)
    return {
        "state": "candidate" if selected else "unavailable",
        "selected_backend": selected.upper() if selected else None,
        "release": release,
        "backends": backends,
    }


def _tail_log(path: Path, limit: int = 12) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:])[-4000:]
    except OSError:
        return ""


def _stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)


def start(log_path: Path | None = None, backend: str = "auto") -> tuple[subprocess.Popen, str, list[dict]]:
    report = probe()
    errors = []
    if sys.platform == "darwin":
        order = ("metal",) if backend in {"auto", "llama", "metal", "lupine"} else ()
    else:
        order = BACKEND_ORDER if backend == "auto" else (("lupine",) if backend == "lupine" else ("cuda", "vulkan"))
    for key in order:
        candidate = report["backends"][key]
        name = candidate.get("name", key.upper())
        if candidate.get("state") != "candidate":
            if candidate.get("reason"):
                errors.append(f"{name}: {candidate['reason']}")
            continue
        server = candidate["server_path"]
        is_lupine = key == "lupine"
        backend_dir = Path(server).parent if is_lupine else Path(candidate["backend_dir"])
        port = LUPINE_PORT if is_lupine else RPC_PORT
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            if listener.connect_ex((RPC_HOST, port)) == 0:
                errors.append(f"{name}: local RPC port {port} is already in use.")
                continue
        command = [server] if is_lupine else [server, "--host", RPC_HOST, "--port", str(port)]
        indices = [str(item["index"]) for item in candidate["devices"]]
        environment = {
            **os.environ,
            "LD_LIBRARY_PATH": str(backend_dir) + (":" + os.environ["LD_LIBRARY_PATH"] if os.environ.get("LD_LIBRARY_PATH") else ""),
        }
        if key == "cuda":
            environment["CUDA_VISIBLE_DEVICES"] = ",".join(indices)
        elif indices:
            if is_lupine:
                environment["CUDA_VISIBLE_DEVICES"] = ",".join(indices)
            else:
                command.extend(["--device", ",".join(indices)])
        if is_lupine:
            environment["LUPINE_PORT"] = str(port)
        proc = None
        try:
            if log_path is not None:
                log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with log_path.open("wb") as log_file:
                    proc = subprocess.Popen(
                        command, cwd=backend_dir, env=environment,
                        stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
            else:
                proc = subprocess.Popen(
                    command, cwd=backend_dir, env=environment,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    tail = _tail_log(log_path) if log_path else ""
                    suffix = f"\n{tail}" if tail else ""
                    raise RuntimeError(f"RPC server exited during startup (code {proc.returncode}).{suffix}")
                try:
                    with socket.create_connection((RPC_HOST, port), timeout=0.25):
                        return proc, name, candidate["devices"]
                except OSError:
                    time.sleep(0.1)
            tail = _tail_log(log_path) if log_path else ""
            suffix = f"\n{tail}" if tail else ""
            raise RuntimeError(f"RPC server did not listen within 15 seconds.{suffix}")
        except Exception as exc:
            if proc is not None:
                _stop_process(proc)
            errors.append(f"{name} runtime failed to start: {exc}")
    raise RuntimeError("No llama.cpp GPU backend could start. " + "; ".join(errors))


def stop(proc: subprocess.Popen | None) -> None:
    if proc is not None:
        _stop_process(proc)


def port_for_backend(backend: str | None) -> int:
    return LUPINE_PORT if backend and backend.upper().startswith("LUPINE") else RPC_PORT
