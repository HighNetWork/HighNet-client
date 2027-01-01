"""Keep GPU RPC services alive independently of the desktop GUI."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from llama_rpc import start_rpc_server, stop_rpc_server
from lupine_rpc import (
    count_client_connections,
    gpu_compatibility_report,
    start_server as start_lupine_server,
    stop_server as stop_lupine_server,
)
from rpc_adapter import AuthenticatedRpcAdapter, load_or_create_material


def _write_json(path: str, data: dict) -> None:
    target = Path(path)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    os.replace(str(temporary), str(target))


def _open_process_wait_handle(pid: int):
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    kernel.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        raise OSError(ctypes.get_last_error(), "Could not open QEMU process for monitoring")
    return handle


def _qemu_has_exited(handle, pid: int) -> bool:
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        kernel.WaitForSingleObject.restype = ctypes.c_uint32
        result = kernel.WaitForSingleObject(handle, 0)
        if result == 0:
            return True
        if result == 0x00000102:  # WAIT_TIMEOUT
            return False
        raise OSError(ctypes.get_last_error(), "Could not query QEMU process state")
    try:
        os.kill(pid, 0)
        return False
    except OSError:
        return True


def _close_handle(handle) -> None:
    if handle and os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel.CloseHandle.restype = ctypes.c_int
        kernel.CloseHandle(handle)


def _run_independent_supervisor(
    bundle_dir: str,
    bind_host: str | None,
    secret_dir: str | None,
    qemu_pid_file: str,
    cancel_file: str,
    state_file: str,
    llama_disabled_reason: str | None = None,
) -> int:
    """Start each backend independently and preserve partial availability."""
    lupine_proc = llama_proc = adapter = adapter_thread = qemu_handle = None
    services: dict[str, dict] = {}
    client_count = 0
    last_probe = 0.0
    restart_attempts = 0

    def publish(state_override: str | None = None) -> None:
        ready = {key: value for key, value in services.items() if value.get("state") == "ready"}
        unavailable = {key: value for key, value in services.items() if value.get("state") != "ready"}
        state = state_override or ("ready" if ready and not unavailable else "partial" if ready else "error")
        transport = "+".join(key for key in ("lupine", "llama") if key in ready)
        primary = ready.get("lupine") or ready.get("llama") or {}
        devices = list(dict.fromkeys(device for item in ready.values() for device in item.get("devices", [])))
        document = {
            "state": state,
            "backend": ", ".join(item.get("backend", key) for key, item in ready.items()) or "GPU RPC",
            "transport": transport or "none",
            "devices": devices,
            "bind_host": ready.get("llama", {}).get("bind_host"),
            "client_address": primary.get("client_address"),
            "server_pid": primary.get("server_pid"),
            "client_count": client_count,
            "client_connected": client_count > 0,
            "services": services,
        }
        if unavailable:
            document["warnings"] = {key: value.get("error") for key, value in unavailable.items()}
        _write_json(state_file, document)

    try:
        try:
            _compatible, excluded = gpu_compatibility_report()
            lupine_proc, name, devices = start_lupine_server(bundle_dir=bundle_dir)
            services["lupine"] = {
                "state": "ready", "backend": name, "devices": devices,
                "server_pid": lupine_proc.pid, "client_address": "10.0.2.2:14833",
                "excluded_devices": [
                    {"name": item["name"], "reason": item["reason"]} for item in excluded
                ],
            }
        except Exception as exc:
            services["lupine"] = {"state": "unavailable", "backend": "LUPINE", "devices": [], "error": str(exc)}

        if llama_disabled_reason:
            services["llama"] = {"state": "unavailable", "backend": "llama.cpp RPC", "devices": [], "error": llama_disabled_reason}
        else:
            try:
                llama_proc, name, devices, llama_details = start_rpc_server(bundle_dir, return_details=True)
                token, _fingerprint = load_or_create_material(secret_dir, bind_host)
                adapter = AuthenticatedRpcAdapter(
                    bind_host, 50053,
                    os.path.join(secret_dir, "rpc-adapter.crt"),
                    os.path.join(secret_dir, "rpc-adapter.key"), token,
                )
                adapter_thread = threading.Thread(target=adapter.serve_forever, daemon=True)
                adapter_thread.start()
                if not adapter.ready.wait(5):
                    raise RuntimeError("Authenticated RPC adapter failed to start.")
                services["llama"] = {
                    "state": "ready", "backend": f"llama.cpp RPC ({name})", "devices": devices,
                    "server_pid": llama_proc.pid, "client_address": "127.0.0.1:50054", "bind_host": bind_host,
                    "excluded_devices": llama_details.get("excluded_devices", []),
                    "diagnostics": llama_details.get("diagnostics", []),
                    "alternatives": llama_details.get("alternatives", {}),
                }
            except Exception as exc:
                if llama_proc is not None:
                    stop_rpc_server(llama_proc)
                    llama_proc = None
                if adapter is not None:
                    adapter.stop()
                    adapter = None
                services["llama"] = {"state": "unavailable", "backend": "llama.cpp RPC", "devices": [], "error": str(exc)}

        if not any(item["state"] == "ready" for item in services.values()):
            raise RuntimeError("; ".join(f"{key}: {value.get('error', 'unavailable')}" for key, value in services.items()))
        publish()

        deadline = time.monotonic() + 300
        pid = None
        while time.monotonic() < deadline:
            if os.path.exists(cancel_file):
                return 0
            try:
                pid = int(Path(qemu_pid_file).read_text(encoding="ascii").strip())
                if pid > 0:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.25)
        if pid is None:
            return 0

        qemu_handle = _open_process_wait_handle(pid)
        while not os.path.exists(cancel_file):
            if lupine_proc is not None and lupine_proc.poll() is not None:
                if restart_attempts < 3:
                    restart_attempts += 1
                    services["lupine"].update(state="restarting", restart_attempt=restart_attempts)
                    publish()
                    time.sleep(2)
                    try:
                        lupine_proc, name, devices = start_lupine_server(bundle_dir=bundle_dir)
                        services["lupine"].update(state="ready", backend=name, devices=devices, server_pid=lupine_proc.pid, error=None)
                        client_count = 0
                    except Exception as exc:
                        services["lupine"].update(state="unavailable", error=str(exc))
                        lupine_proc = None
                else:
                    services["lupine"].update(state="unavailable", error="LUPINE restart limit reached.")
                    lupine_proc = None
                publish()
            if llama_proc is not None and llama_proc.poll() is not None:
                services["llama"].update(state="unavailable", error="llama.cpp RPC server exited while QEMU was running.")
                llama_proc = None
                if adapter is not None:
                    adapter.stop()
                    adapter = None
                publish()
            if lupine_proc is None and llama_proc is None:
                raise RuntimeError("All GPU RPC backends exited while QEMU was running.")
            if lupine_proc is not None and time.monotonic() - last_probe >= 2.0:
                last_probe = time.monotonic()
                new_count = count_client_connections(lupine_proc.pid)
                if new_count != client_count:
                    client_count = new_count
                    publish()
            if _qemu_has_exited(qemu_handle, pid):
                break
            time.sleep(0.5)
        return 0
    except Exception as exc:
        try:
            _write_json(state_file, {"state": "error", "error": str(exc), "services": services})
        except OSError:
            pass
        return 1
    finally:
        _close_handle(qemu_handle)
        if adapter is not None:
            adapter.stop()
        if adapter_thread is not None:
            adapter_thread.join(timeout=2)
        stop_lupine_server(lupine_proc)
        stop_rpc_server(llama_proc)


def run_supervisor(
    bundle_dir: str,
    bind_host: str | None,
    secret_dir: str | None,
    qemu_pid_file: str,
    cancel_file: str,
    state_file: str,
    backend: str = "llama",
    llama_disabled_reason: str | None = None,
) -> int:
    """Own the selected host GPU service until QEMU exits or startup is cancelled."""
    if backend in {"both", "auto"}:
        return _run_independent_supervisor(
            bundle_dir, bind_host, secret_dir, qemu_pid_file,
            cancel_file, state_file, llama_disabled_reason,
        )
    rpc_proc = None
    lupine_proc = None
    adapter = None
    adapter_thread = None
    qemu_handle = None
    try:
        if backend in {"lupine", "both"}:
            lupine_proc, lupine_name, lupine_devices = start_lupine_server(bundle_dir=bundle_dir)
        if backend in {"llama", "both"}:
            llama_proc, llama_name, llama_devices = start_rpc_server(bundle_dir)
            token, _fingerprint = load_or_create_material(secret_dir, bind_host)
            adapter = AuthenticatedRpcAdapter(
                bind_host,
                50053,
                os.path.join(secret_dir, "rpc-adapter.crt"),
                os.path.join(secret_dir, "rpc-adapter.key"),
                token,
            )
            adapter_thread = threading.Thread(target=adapter.serve_forever, daemon=True)
            adapter_thread.start()
            if not adapter.ready.wait(5):
                raise RuntimeError("Authenticated RPC adapter failed to start.")
        if backend == "lupine":
            rpc_proc, backend_name, devices = lupine_proc, lupine_name, lupine_devices
            client_address = "10.0.2.2:14833"
            bind_host = None
            client_count = 0
            last_client_probe = 0.0
        elif backend == "llama":
            rpc_proc, backend_name, devices = llama_proc, llama_name, llama_devices
            client_address = "127.0.0.1:50054"
        elif backend == "both":
            rpc_proc, backend_name, devices = lupine_proc, "LUPINE + llama.cpp RPC", lupine_devices
            client_address = "10.0.2.2:14833"
            client_count = 0
            last_client_probe = 0.0
        else:
            raise RuntimeError(f"Unsupported GPU RPC backend: {backend}")

        service_state = {
            "state": "ready",
            "backend": backend_name,
            "transport": backend,
            "devices": devices,
            "bind_host": bind_host,
            "client_address": client_address,
            "server_pid": rpc_proc.pid,
            "client_count": 0,
            "client_connected": False,
        }
        if backend == "both":
            service_state.update({
                "services": {
                    "lupine": {"backend": lupine_name, "server_pid": lupine_proc.pid, "client_address": "10.0.2.2:14833"},
                    "llama": {"backend": llama_name, "server_pid": llama_proc.pid, "client_address": "127.0.0.1:50054"},
                },
                "llama_bind_host": bind_host,
                "llama_devices": llama_devices,
            })
        _write_json(state_file, service_state)

        # The GUI writes QEMU's PID after it has started. If the GUI closes,
        # this process remains and owns both GPU RPC services until QEMU exits.
        # QEMU startup may wait for HighNet network authorization before the
        # launcher can publish the VM PID to this independent process.
        deadline = time.monotonic() + 300
        pid = None
        while time.monotonic() < deadline:
            if os.path.exists(cancel_file):
                return 0
            try:
                pid = int(Path(qemu_pid_file).read_text(encoding="ascii").strip())
                if pid > 0:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.25)
        if pid is None:
            return 0

        qemu_handle = _open_process_wait_handle(pid)
        restart_attempts = 0
        while not os.path.exists(cancel_file):
            if rpc_proc.poll() is not None:
                if backend != "lupine" or restart_attempts >= 3:
                    raise RuntimeError(f"{backend_name} server exited while QEMU was running.")
                restart_attempts += 1
                _write_json(state_file, {
                    "state": "restarting",
                    "backend": backend_name,
                    "transport": backend,
                    "devices": devices,
                    "client_address": client_address,
                    "restart_attempt": restart_attempts,
                })
                time.sleep(2)
                rpc_proc, backend_name, devices = start_lupine_server(bundle_dir=bundle_dir)
                client_count = 0
                last_client_probe = 0.0
                service_state.update({
                    "state": "ready",
                    "backend": backend_name,
                    "server_pid": rpc_proc.pid,
                    "client_count": 0,
                    "client_connected": False,
                    "restart_attempt": restart_attempts,
                })
                _write_json(state_file, service_state)
            if backend == "both" and llama_proc.poll() is not None:
                raise RuntimeError("llama.cpp RPC server exited while QEMU was running.")
            if backend == "lupine" and time.monotonic() - last_client_probe >= 2.0:
                last_client_probe = time.monotonic()
                count = count_client_connections(rpc_proc.pid)
                if count != client_count:
                    client_count = count
                    service_state["client_count"] = count
                    service_state["client_connected"] = count > 0
                    _write_json(state_file, service_state)
            if _qemu_has_exited(qemu_handle, pid):
                break
            time.sleep(0.5)
        return 0
    except Exception as exc:
        try:
            _write_json(state_file, {"state": "error", "error": str(exc)})
        except OSError:
            pass
        return 1
    finally:
        _close_handle(qemu_handle)
        if adapter is not None:
            adapter.stop()
        if adapter_thread is not None:
            adapter_thread.join(timeout=2)
        if backend == "lupine":
            stop_lupine_server(rpc_proc)
        elif backend == "both":
            stop_lupine_server(lupine_proc)
            stop_rpc_server(llama_proc)
        else:
            stop_rpc_server(rpc_proc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-dir", required=True)
    parser.add_argument("--bind-host", required=True)
    parser.add_argument("--secret-dir", required=True)
    parser.add_argument("--backend", choices=("lupine", "llama", "both", "auto"), default="llama")
    parser.add_argument("--llama-disabled-reason")
    parser.add_argument("--qemu-pid-file", required=True)
    parser.add_argument("--cancel-file", required=True)
    parser.add_argument("--state-file", required=True)
    args = parser.parse_args(argv)
    return run_supervisor(
        args.bundle_dir,
        args.bind_host,
        args.secret_dir,
        args.qemu_pid_file,
        args.cancel_file,
        args.state_file,
        args.backend,
        args.llama_disabled_reason,
    )


if __name__ == "__main__":
    raise SystemExit(main())
