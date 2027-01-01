"""Lifecycle helpers for the bundled llama.cpp RPC server."""

import os
import re
import json
import hashlib
import socket
import subprocess
import time
from pathlib import Path


RPC_PORT = 50052
RPC_ADAPTER_PORT = 50053
VM_RPC_CLIENT_PORT = 50054
CUDA_DRIVER_MIN_MINOR_COMPAT = (528, 33)


def _rpc_server_candidates(bundle_dir):
    manifest = _load_manifest(bundle_dir)
    root = os.path.join(bundle_dir, "llama-runtime")
    # Prefer CUDA on NVIDIA when its bundled runtime and host driver work;
    # Vulkan is the cross-vendor fallback for NVIDIA/AMD/Intel GPUs.
    return [
        ("CUDA" if name == "cuda" else "Vulkan", os.path.join(root, entry["directory"], manifest["server_executable"]["relative_path"]))
        for name, entry in manifest["backends"].items()
    ]


def _load_manifest(bundle_dir):
    path = Path(bundle_dir) / "llama-runtime" / "MANIFEST.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"llama.cpp runtime manifest is missing or invalid: {exc}") from None
    if manifest.get("schema_version") != 1 or manifest.get("host") != {"os": "windows", "architecture": "x86_64"}:
        raise RuntimeError("llama.cpp runtime manifest has an unsupported schema or host target.")
    if not isinstance(manifest.get("backends"), dict) or not manifest.get("server_executable", {}).get("relative_path"):
        raise RuntimeError("llama.cpp runtime manifest is incomplete.")
    return manifest


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _query_nvidia_driver_info():
    """Best-effort inventory used to explain CUDA driver eligibility."""
    command = [
        "nvidia-smi", "--query-gpu=index,name,driver_version,compute_cap,memory.total",
        "--format=csv,noheader,nounits",
    ]
    try:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return {}, "nvidia-smi is unavailable; driver version could not be independently checked."
    if completed.returncode != 0:
        return {}, (completed.stdout or "nvidia-smi could not query the NVIDIA driver.").strip()
    devices = {}
    for line in (completed.stdout or "").splitlines():
        fields = [part.strip() for part in line.split(",")]
        if len(fields) != 5:
            continue
        index, name, driver, capability, memory = fields
        devices[index] = {
            "index": int(index), "name": name, "driver_version": driver,
            "compute_capability": capability, "memory_mib": memory,
        }
    return devices, None


def _driver_tuple(version):
    match = re.match(r"^(\d+)\.(\d+)", str(version or ""))
    return (int(match.group(1)), int(match.group(2))) if match else None


def _cuda_device_exclusion_reason(device, entry, enumerated=True):
    min_cc = float(entry["compute_capability"]["min"])
    max_cc = float(entry["compute_capability"]["max"])
    capability = device.get("compute_capability")
    try:
        value = float(capability)
    except (TypeError, ValueError):
        value = None
    if value is not None and (value < min_cc or value > max_cc):
        return f"Compute capability {capability} is outside this CUDA {entry['toolkit']} bundle range {min_cc:.1f}–{max_cc:.1f}."
    driver_min = _driver_tuple(entry.get("windows_driver_min_minor_compat"))
    driver_version = device.get("driver_version")
    parsed_driver = _driver_tuple(driver_version)
    if driver_min and parsed_driver and parsed_driver < driver_min:
        return f"NVIDIA driver {driver_version} is below the CUDA minor-compatibility floor {entry['windows_driver_min_minor_compat']}."
    if not enumerated:
        return "This CUDA runtime did not enumerate the adapter; Vulkan is probed separately."
    return None


def _short_probe_diagnostics(output):
    relevant = [
        line.strip() for line in (output or "").splitlines()
        if re.search(r"error|failed|unable|not found|unsupported|vulkan|cuda", line, re.IGNORECASE)
    ]
    return relevant[-5:]


def _probe_backend(bundle_dir, backend_name, entry, manifest):
    backend_key = backend_name.lower()
    root = Path(bundle_dir) / "llama-runtime"
    server_path = root / entry["directory"] / manifest["server_executable"]["relative_path"]
    report = {
        "name": backend_name,
        "state": "unavailable",
        "runtime": entry.get("toolkit") or manifest.get("release"),
        "devices": [],
        "excluded_devices": [],
        "reason": None,
        "diagnostics": [],
        "server_path": str(server_path),
        "device_indices": [],
    }
    required = [manifest["server_executable"]["relative_path"], *entry.get("required_files", [])]
    missing = [name for name in dict.fromkeys(required) if not (root / entry["directory"] / name).is_file()]
    if missing:
        report["reason"] = "Runtime files are missing: " + ", ".join(missing)
        return report

    expected_hash = manifest["server_executable"].get("sha256")
    try:
        actual_hash = _sha256_file(server_path)
    except OSError as exc:
        report["reason"] = f"Could not read the bundled RPC server: {exc}"
        return report
    if expected_hash and actual_hash.lower() != expected_hash.lower():
        report["reason"] = "The bundled RPC server failed its pinned SHA-256 check."
        report["diagnostics"] = [f"expected {expected_hash}", f"got {actual_hash}"]
        return report

    try:
        completed = subprocess.run(
            [str(server_path), "--help"], cwd=str(server_path.parent),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        report["reason"] = f"{backend_name} device probe failed: {exc}"
        return report

    output = completed.stdout or ""
    report["diagnostics"] = _short_probe_diagnostics(output)
    if backend_key == "cuda":
        count_match = re.search(r"ggml_cuda_init:\s*found\s+(\d+)\s+CUDA devices", output, re.IGNORECASE)
        matches = re.findall(
            r"Device\s+(\d+):\s*(.+?),\s*compute capability\s+([\d.]+)", output, re.IGNORECASE
        )
        nvidia_devices, nvidia_error = _query_nvidia_driver_info()
        if count_match is None:
            report["reason"] = "CUDA backend did not report device enumeration; check NVIDIA driver/runtime."
            report["excluded_devices"] = [
                {**device, "reason": _cuda_device_exclusion_reason(device, entry, enumerated=False)} for device in nvidia_devices.values()
            ]
            if nvidia_error:
                report["diagnostics"].append(nvidia_error)
            return report
        if int(count_match.group(1)) < 1:
            report["reason"] = "CUDA backend found no NVIDIA CUDA devices."
            report["excluded_devices"] = [
                {**device, "reason": _cuda_device_exclusion_reason(device, entry, enumerated=False)} for device in nvidia_devices.values()
            ]
            if nvidia_error:
                report["diagnostics"].append(nvidia_error)
            return report
        if not matches:
            report["reason"] = "CUDA reported devices but compute capability could not be read."
            return report

        for raw_index, name, raw_capability in matches:
            index = int(raw_index)
            driver_device = nvidia_devices.get(str(index), {})
            driver_version = driver_device.get("driver_version")
            details = {
                "index": index, "name": name.strip(),
                "compute_capability": raw_capability,
                "driver_version": driver_version,
            }
            reason = _cuda_device_exclusion_reason(
                {**driver_device, "compute_capability": raw_capability, "driver_version": driver_version}, entry
            )
            driver_recommended = _driver_tuple(entry.get("windows_driver_recommended"))
            parsed_driver = _driver_tuple(driver_version)
            if reason:
                report["excluded_devices"].append({**details, "reason": reason})
            else:
                if driver_version is None:
                    details["warning"] = "CUDA enumerated this device, but nvidia-smi driver version could not be verified."
                elif driver_recommended and parsed_driver and parsed_driver < driver_recommended:
                    details["warning"] = (
                        f"Driver {driver_version} is below the CUDA 12.4 release driver "
                        f"{entry['windows_driver_recommended']}; operation relies on CUDA minor-version compatibility."
                    )
                report["devices"].append(details)
                report["device_indices"].append(index)
        enumerated_indices = {int(raw_index) for raw_index, _name, _capability in matches}
        for index, device in nvidia_devices.items():
            if int(index) not in enumerated_indices:
                report["excluded_devices"].append({
                    **device,
                    "reason": _cuda_device_exclusion_reason(device, entry, enumerated=False),
                })
        if report["devices"]:
            report["state"] = "candidate"
            if nvidia_error:
                report["warning"] = nvidia_error
        else:
            report["reason"] = "; ".join(item["reason"] for item in report["excluded_devices"]) or "No CUDA device passed compatibility checks."
        return report

    count_match = re.search(r"ggml_vulkan:\s*Found\s+(\d+)\s+Vulkan devices", output, re.IGNORECASE)
    matches = re.findall(r"ggml_vulkan:\s*(\d+)\s*=\s*(.+?)\s*\|", output, re.IGNORECASE)
    if count_match is None:
        report["reason"] = "Vulkan backend did not report device enumeration; check the GPU's Vulkan driver/runtime."
        return report
    if int(count_match.group(1)) < 1 or not matches:
        report["reason"] = "Vulkan backend found no usable GPU devices."
        return report
    for raw_index, name in matches:
        report["devices"].append({"index": int(raw_index), "name": name.strip()})
        report["device_indices"].append(int(raw_index))
    report["state"] = "candidate"
    return report


def probe_gpu_backends(bundle_dir):
    """Return preflight candidates and per-device exclusion reasons without starting listeners."""
    manifest = _load_manifest(bundle_dir)
    backends = {
        name: _probe_backend(bundle_dir, name, entry, manifest)
        for name, entry in manifest["backends"].items()
    }
    selected = next((name for name in ("cuda", "vulkan") if backends.get(name, {}).get("state") == "candidate"), None)
    return {
        "state": "candidate" if selected else "unavailable",
        "release": manifest["release"],
        "selected_backend": selected.upper() if selected else None,
        "backends": backends,
    }


def _tail_log(path, limit=12):
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-limit:])[-4000:]
    except OSError:
        return ""


def start_rpc_server(bundle_dir, port=RPC_PORT, return_details=False):
    """Start the best compatible llama.cpp RPC backend, falling back on failure."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if listener.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"Local RPC port {port} is already in use.")

    report = probe_gpu_backends(bundle_dir)
    backend_errors = []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for backend_key in ("cuda", "vulkan"):
        candidate = report["backends"].get(backend_key, {})
        if candidate.get("state") != "candidate":
            if candidate.get("reason"):
                backend_errors.append(f"{backend_key.upper()}: {candidate['reason']}")
            continue
        backend_name = "CUDA" if backend_key == "cuda" else "Vulkan"
        server_path = candidate["server_path"]
        command = [server_path, "--host", "127.0.0.1", "--port", str(port)]
        environment = {
            **os.environ,
            "PATH": os.path.dirname(server_path) + os.pathsep + os.environ.get("PATH", ""),
        }
        indices = candidate.get("device_indices", [])
        if backend_key == "cuda":
            environment["CUDA_VISIBLE_DEVICES"] = ",".join(map(str, indices))
        elif indices:
            command.extend(["--device", ",".join(map(str, indices))])

        proc = None
        log_path = os.path.join(os.path.dirname(server_path), "logs", f"llama-rpc-{backend_key}-{port}.log")
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            with open(log_path, "wb") as log_file:
                proc = subprocess.Popen(
                    command,
                    cwd=os.path.dirname(server_path),
                    stdin=subprocess.DEVNULL,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    creationflags=flags,
                    env=environment,
                )
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    log_tail = _tail_log(log_path)
                    suffix = f"\n{log_tail}" if log_tail else ""
                    raise RuntimeError(f"server exited during startup (code {proc.returncode}).{suffix}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                        devices = [item["name"] for item in candidate.get("devices", [])]
                        if return_details:
                            details = {
                                "selected_backend": backend_name,
                                "devices": candidate.get("devices", []),
                                "excluded_devices": [
                                    {**device, "backend": name.upper()}
                                    for name, value in report["backends"].items()
                                    for device in value.get("excluded_devices", [])
                                ],
                                "diagnostics": list(candidate.get("diagnostics", [])) + [
                                    f"{name.upper()}: {value['reason']}"
                                    for name, value in report["backends"].items()
                                    if name != backend_key and value.get("reason")
                                ],
                                "alternatives": {
                                    key: {k: v for k, v in value.items() if k not in {"server_path", "device_indices"}}
                                    for key, value in report["backends"].items() if key != backend_key
                                },
                            }
                            return proc, backend_name, devices, details
                        return proc, backend_name, devices
                except OSError:
                    time.sleep(0.1)
            log_tail = _tail_log(log_path)
            suffix = f"\n{log_tail}" if log_tail else ""
            raise RuntimeError(f"server did not listen within 15 seconds.{suffix}")
        except Exception as exc:
            if proc is not None:
                stop_rpc_server(proc)
            message = f"{backend_name} runtime failed to start: {exc}"
            backend_errors.append(message)
            candidate["state"] = "unavailable"
            candidate["reason"] = message
            candidate["diagnostics"] = list(candidate.get("diagnostics", [])) + [message]

    detail = "; ".join(backend_errors) or "No GPU-compatible CUDA or Vulkan backend was detected."
    raise RuntimeError(f"No llama.cpp GPU backend could start. {detail}")


def stop_rpc_server(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)
    except OSError:
        pass
