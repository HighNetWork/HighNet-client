# -*- coding: utf-8 -*-
"""
Локальный HTTP-сервер для веб-интерфейса HighNetwork (pywebview).
API: конфигурация, запуск/остановка VM, статус, прокси device-status с порта 3004.
Секретная информация (IP, VNC, SSH) не отдаётся клиенту.
"""

import os
import sys
import json
import hashlib
import filecmp
import time
import threading
import queue
import shutil
import subprocess
import socket
import hmac
import secrets
import ipaddress
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

# Добавляем корень проекта в path для импорта start_vm
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from start_vm import (
    get_runtime_dir,
    get_bundle_dir,
    get_host_memory_mb,
    load_last_profile,
    save_last_profile,
    get_qcow2_virtual_size_gb,
    get_qcow2_actual_size_gb,
    clamp_int,
    ensure_qcow2,
    resize_qcow2_if_needed,
    launch_vm,
    find_running_qemu,
    vm_launch_lock,
    fetch_vm_device_status_json,
    DEFAULT_RAM_MB,
    DEFAULT_CPU_CORES,
)
from llama_rpc import (
    RPC_PORT as GPU_RPC_PORT,
    RPC_ADAPTER_PORT,
    VM_RPC_CLIENT_PORT,
    probe_gpu_backends,
)
from rpc_adapter import load_or_create_material
from lupine_rpc import LUPINE_PORT, ensure_server_binary, gpu_compatibility_report as lupine_gpu_compatibility_report, query_host_gpu_metrics


# Глобальное состояние (как в старом show_app)
_app_state = {
    "proc": None,
    "vm_state": None,
    "rpc_proc": None,
    "rpc_info": None,
    "rpc_control": None,
    "gpu_sharing": False,
    "launch_cancel": None,
    "launch_log": [],
    "launch_done": True,
    "log_queue": queue.Queue(),
}
_SUPPORTED_LANGUAGES = {"ru", "en", "de", "es", "fr", "zh", "auto"}


class _AttachedRpcSupervisor:
    """Process-like handle for a detached RPC supervisor reattached by session files."""

    def __init__(self, control, rpc_info):
        self.control = control
        self.rpc_info = rpc_info
        self.bind_host = rpc_info.get("bind_host") or "127.0.0.1"

    @staticmethod
    def _port_is_listening(host, port):
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return True
        except OSError:
            return False

    def poll(self):
        transport = str(self.rpc_info.get("transport", ""))
        services = self.rpc_info.get("services") or {}
        active = []
        if "lupine" in transport or services.get("lupine", {}).get("state") == "ready":
            active.append(self._port_is_listening("127.0.0.1", LUPINE_PORT))
        if "llama" in transport or services.get("llama", {}).get("state") == "ready":
            active.append(
                self._port_is_listening("127.0.0.1", GPU_RPC_PORT)
                and self._port_is_listening(self.bind_host, RPC_ADAPTER_PORT)
            )
        if active and any(active):
            return None
        return 0

    def wait(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired("HighNet RPC supervisor", timeout)
            time.sleep(0.1)
        return 0

    def terminate(self):
        Path(self.control["cancel_file"]).touch(exist_ok=True)

    def kill(self):
        self.terminate()


def _resolve_rpc_adapter_network():
    """Choose one active physical private IPv4 interface for the TLS adapter."""
    override = os.environ.get("HIGHNET_RPC_ADAPTER_BIND", "").strip()
    if override:
        ipaddress.ip_address(override)
        command = (
            f"$a=Get-NetIPAddress -AddressFamily IPv4 -IPAddress '{override}' "
            "-ErrorAction SilentlyContinue; if($a){$a | Select-Object InterfaceAlias,IPAddress,PrefixLength | ConvertTo-Json -Compress}"
        )
    else:
        command = (
            "Get-NetAdapter -Physical | Where-Object {$_.Status -eq 'Up'} | "
            "ForEach-Object {Get-NetIPAddress -InterfaceIndex $_.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue} | "
            "Where-Object {$_.IPAddress -notmatch '^(127|169\\.254)\\.'} | "
            "Select-Object InterfaceAlias,IPAddress,PrefixLength | ConvertTo-Json -Compress"
        )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0 or not completed.stdout.strip():
        raise RuntimeError("No active physical LAN IPv4 address found for the RPC adapter.")
    try:
        parsed = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Could not parse the LAN interface list.") from exc
    rows = parsed if isinstance(parsed, list) else [parsed]
    rows = [
        row for row in rows
        if isinstance(row, dict)
        and row.get("IPAddress")
        and ipaddress.ip_address(row["IPAddress"]).is_private
    ]
    if override:
        rows = [row for row in rows if row.get("IPAddress") == override]
    if len(rows) != 1:
        raise RuntimeError(
            "RPC adapter needs exactly one active physical private IPv4 interface; "
            "set HIGHNET_RPC_ADAPTER_BIND to the intended LAN address."
        )
    row = rows[0]
    interface = ipaddress.ip_interface(f"{row['IPAddress']}/{int(row['PrefixLength'])}")
    return row["IPAddress"], str(interface.network), row.get("InterfaceAlias", "")


def _ensure_rpc_adapter_firewall(bind_ip, subnet, interface_alias):
    """Allow only the LAN adapter path and block direct unauthenticated RPC ingress."""
    alias = interface_alias.replace("'", "''")
    command = (
        f"$profile=(Get-NetConnectionProfile -InterfaceAlias '{alias}' -ErrorAction Stop | "
        "Select-Object -First 1 -ExpandProperty NetworkCategory).ToString(); "
        "$allow='HighNet RPC adapter LAN 50053'; "
        "if(-not (Get-NetFirewallRule -DisplayName $allow -ErrorAction SilentlyContinue)){"
        f"New-NetFirewallRule -DisplayName $allow -Direction Inbound -Action Allow -Protocol TCP -LocalPort {RPC_ADAPTER_PORT} "
        f"-LocalAddress '{bind_ip}' -RemoteAddress '{subnet}' -Profile $profile | Out-Null}}; "
        "$block='HighNet block unauthenticated RPC 50052'; "
        "if(-not (Get-NetFirewallRule -DisplayName $block -ErrorAction SilentlyContinue)){"
        f"New-NetFirewallRule -DisplayName $block -Direction Inbound -Action Block -Protocol TCP -LocalPort {GPU_RPC_PORT} "
        "-Profile Any | Out-Null}; "
        "Write-Output 'FIREWALL_OK'"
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
    if completed.returncode != 0 or "FIREWALL_OK" not in completed.stdout:
        raise RuntimeError(
            "Could not configure the scoped RPC adapter firewall rule: "
            + (completed.stderr or completed.stdout).strip()
        )


def _start_gpu_services(bundle_dir, backend="auto"):
    llama_disabled_reason = None
    bind_ip = ""
    if backend in {"llama", "both", "auto"}:
        try:
            bind_ip, subnet, alias = _resolve_rpc_adapter_network()
            _ensure_rpc_adapter_firewall(bind_ip, subnet, alias)
        except Exception as exc:
            if backend == "llama":
                raise
            llama_disabled_reason = f"RPC adapter network/firewall setup failed: {exc}"
    elif backend == "lupine":
        bind_ip = ""
    else:
        raise RuntimeError(f"Unsupported GPU backend: {backend}")
    secret_dir = os.path.join(
        os.environ.get("LOCALAPPDATA", get_runtime_dir()),
        "HighNet",
        "secrets",
    )
    if backend in {"llama", "both", "auto"} and llama_disabled_reason is None:
        try:
            load_or_create_material(secret_dir, bind_ip)
        except Exception as exc:
            if backend == "llama":
                raise
            llama_disabled_reason = f"RPC adapter identity setup failed: {exc}"

    control_dir = os.path.join(
        os.environ.get("LOCALAPPDATA", get_runtime_dir()),
        "HighNet",
        "rpc-sessions",
        uuid.uuid4().hex,
    )
    os.makedirs(control_dir, exist_ok=False)
    control = {
        "pid_file": os.path.join(control_dir, "qemu.pid"),
        "cancel_file": os.path.join(control_dir, "cancel"),
        "state_file": os.path.join(control_dir, "state.json"),
        "directory": control_dir,
        "backend": backend,
    }
    if getattr(sys, "frozen", False):
        command = [sys.executable]
    else:
        command = [sys.executable, os.path.join(_here, "start_vm.py")]
    command.extend([
        "--highnet-rpc-supervisor",
        "--bundle-dir", bundle_dir,
        "--bind-host", bind_ip or "127.0.0.1",
        "--secret-dir", secret_dir,
        "--backend", backend,
        "--qemu-pid-file", control["pid_file"],
        "--cancel-file", control["cancel_file"],
        "--state-file", control["state_file"],
    ])
    if llama_disabled_reason:
        command.extend(["--llama-disabled-reason", llama_disabled_reason])
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "DETACHED_PROCESS", 0
    )
    proc = subprocess.Popen(
        command,
        cwd=_here,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )
    control["proc"] = proc

    # LUPINE startup plus CUDA/Vulkan device probes can take longer on hosts
    # with a broken/slow display driver; keep within the UI's 300s launch budget.
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            _stop_gpu_supervisor(control)
            raise RuntimeError("GPU RPC supervisor exited before it became ready.")
        try:
            with open(control["state_file"], "r", encoding="utf-8") as state_file:
                state = json.load(state_file)
            if state.get("state") == "error":
                _stop_gpu_supervisor(control)
                raise RuntimeError(state.get("error") or "GPU RPC supervisor failed.")
            if state.get("state") in {"ready", "partial"}:
                return proc, state, control
        except (OSError, ValueError):
            pass
        time.sleep(0.1)

    _stop_gpu_supervisor(control)
    raise RuntimeError("GPU RPC services did not become ready in time.")


def _gpu_compatibility_report(bundle_dir):
    """Static/preflight GPU check. Candidate means detectable, not runtime-ready."""
    try:
        llama_probe = probe_gpu_backends(bundle_dir)
        llama_backends = llama_probe.get("backends", {})
        selected = llama_probe.get("selected_backend")
        selected_report = llama_backends.get((selected or "").lower(), {})
        llama = {
            "state": "candidate" if selected else "unavailable",
            "selected_backend": selected,
            "devices": selected_report.get("devices", []),
            "excluded_devices": [
                device
                for item in llama_backends.values()
                for device in item.get("excluded_devices", [])
            ],
            "reason": None if selected else "; ".join(
                f"{name.upper()}: {item.get('reason')}"
                for name, item in llama_backends.items() if item.get("reason")
            ) or "No compatible CUDA or Vulkan GPU was detected.",
            "backends": {
                name: {
                    key: value for key, value in item.items()
                    if key not in {"server_path", "device_indices"}
                }
                for name, item in llama_backends.items()
            },
        }
    except Exception as exc:
        llama = {"state": "unavailable", "selected_backend": None, "devices": [], "excluded_devices": [], "reason": str(exc), "backends": {}}

    try:
        _eligible, excluded = lupine_gpu_compatibility_report()
        _path, build, devices = ensure_server_binary(bundle_dir)
        lupine = {
            "state": "candidate",
            "backend": f"LUPINE CUDA {build['cuda']}",
            "devices": devices,
            "excluded_devices": [{"name": item["name"], "reason": item["reason"]} for item in excluded],
            "reason": None,
        }
    except Exception as exc:
        try:
            _eligible, excluded = lupine_gpu_compatibility_report()
            excluded_devices = [{"name": item["name"], "reason": item["reason"]} for item in excluded]
        except Exception:
            excluded_devices = []
        lupine = {
            "state": "unavailable", "backend": "LUPINE", "devices": [],
            "excluded_devices": excluded_devices, "reason": str(exc),
        }

    can_start = llama["state"] == "candidate" or lupine["state"] == "candidate"
    return {
        "state": "candidate" if can_start else "unavailable",
        "can_start": can_start,
        "backends": {"lupine": lupine, "llama": llama},
    }


def _stop_gpu_supervisor(control):
    if not control:
        return
    try:
        Path(control["cancel_file"]).touch(exist_ok=True)
    except (OSError, KeyError):
        pass
    proc = control.get("proc")
    stopped = proc is None
    if proc is not None:
        try:
            proc.wait(timeout=15)
            stopped = True
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
                proc.wait(timeout=3)
                stopped = True
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                    stopped = True
                except OSError:
                    pass
                except subprocess.TimeoutExpired:
                    pass
        if not stopped:
            try:
                stopped = proc.poll() is not None
            except Exception:
                stopped = False
    directory = control.get("directory")
    if directory and stopped:
        shutil.rmtree(directory, ignore_errors=True)


def _stop_gpu_services():
    _stop_gpu_supervisor(_app_state.get("rpc_control"))
    _app_state["rpc_proc"] = None
    _app_state["rpc_info"] = None
    _app_state["rpc_control"] = None
    _app_state["gpu_sharing"] = False


def _show_windows_notification(title, text):
    """Системное уведомление Windows: ctypes MessageBox — без зависимостей, работает из любого потока."""
    if sys.platform != "win32":
        return
    title = title or "HighNetwork"
    text = text or ""
    def _show():
        try:
            import ctypes
            from ctypes import wintypes
            MB_OK = 0x00
            MB_ICONINFORMATION = 0x40
            MB_TOPMOST = 0x40000
            user32 = ctypes.windll.user32
            user32.MessageBoxW.restype = wintypes.INT
            user32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
            user32.MessageBoxW(None, text, title, MB_OK | MB_ICONINFORMATION | MB_TOPMOST)
        except Exception:
            pass
    threading.Thread(target=_show, daemon=True).start()


# --- Автозагрузка VM (Windows Task Scheduler) ---
AUTOSTART_TASK_NAME = "HighNetwork VM"
AUTOSTART_BAT_NAME = "highnetwork_autostart.bat"


def _autostart_bat_path():
    return os.path.join(get_runtime_dir(), AUTOSTART_BAT_NAME)


def _stable_autostart_dir():
    return os.path.join(
        os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
        "HighNet",
        "runtime-tui",
    )


def _stable_autostart_launcher(source=None):
    # Keep a versioned side-by-side path: a previous launcher can stay alive
    # while its QEMU child is running, and Windows locks that executable.
    if source is None and getattr(sys, "frozen", False):
        source = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "HighNetAutostart.exe")
    if source and os.path.isfile(source):
        digest = hashlib.sha256()
        with open(source, "rb") as launcher_file:
            for block in iter(lambda: launcher_file.read(1024 * 1024), b""):
                digest.update(block)
        name = f"HighNetAutostart-{digest.hexdigest()[:16]}.exe"
    else:
        name = "HighNetAutostart-current.exe"
    return os.path.join(_stable_autostart_dir(), name)


def _install_stable_autostart_launcher():
    """Install the tiny launcher at a path that survives one-file extraction."""
    if not getattr(sys, "frozen", False):
        return None
    source = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "HighNetAutostart.exe")
    if not os.path.isfile(source):
        raise RuntimeError("The packaged windowless autostart launcher is missing.")
    target = _stable_autostart_launcher(source)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.normcase(os.path.abspath(source)) != os.path.normcase(os.path.abspath(target)):
        if not os.path.isfile(target) or not filecmp.cmp(source, target, shallow=False):
            temporary = target + ".new"
            shutil.copy2(source, temporary)
            os.replace(temporary, target)
    return target


def _autostart_preference_path():
    return os.path.join(get_runtime_dir(), ".highnet_autostart.json")


def _load_autostart_preference():
    try:
        with open(_autostart_preference_path(), "r", encoding="utf-8") as pref_file:
            value = json.load(pref_file).get("enabled")
        return value if isinstance(value, bool) else None
    except (OSError, ValueError, TypeError):
        return None


def _save_autostart_preference(enabled):
    path = _autostart_preference_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as pref_file:
        json.dump({"enabled": bool(enabled)}, pref_file)
    os.replace(tmp_path, path)


def _is_autostart_task_registered():
    """Check whether the Windows logon task is registered."""
    if sys.platform != "win32":
        return False
    try:
        r = subprocess.run(
            ["schtasks", "/query", "/tn", AUTOSTART_TASK_NAME, "/fo", "list"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=0x08000000,
        )
        return r.returncode == 0
    except Exception:
        return False


def _get_autostart_enabled():
    """The switch reflects the actual scheduled task, not just saved preference."""
    return _is_autostart_task_registered()


def _repair_autostart_task():
    """Repair the logon task and migrate away from the Unicode batch launcher."""
    if sys.platform != "win32":
        return False
    preference = _load_autostart_preference()
    task_exists = _is_autostart_task_registered()
    legacy_batch = task_exists and _autostart_task_uses_legacy_batch()
    should_restore = preference is True and (not task_exists or legacy_batch)
    should_migrate = preference is None and legacy_batch
    if should_restore or should_migrate:
        ok, error = _set_autostart_enabled(True)
        if not ok:
            print(f"[!] Could not restore the enabled HighNet autostart task: {error}")
            return False
        # A logon trigger created after the user has logged in will not fire
        # until next sign-in, so catch this session up using the same task.
        _run_autostart_task()
        return True
    if preference is None and task_exists:
        try:
            _save_autostart_preference(True)
        except OSError as exc:
            print(f"[!] Could not persist HighNet autostart preference: {exc}")
    return False


def _autostart_task_uses_legacy_batch():
    """Detect old batch tasks and old visible TUI console launch tasks."""
    try:
        result = subprocess.run(
            ["schtasks", "/query", "/tn", AUTOSTART_TASK_NAME, "/xml"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            creationflags=0x08000000,
        )
        xml_bytes = result.stdout or b""
        if b"highnetwork_autostart.bat" in xml_bytes.lower():
            return True
        root = ET.fromstring(xml_bytes)
        command = next((node.text or "" for node in root.iter() if node.tag.endswith("}Command")), "")
        arguments = next((node.text or "" for node in root.iter() if node.tag.endswith("}Arguments")), "")
        command_path = os.path.normcase(os.path.abspath(command.strip().strip('"')))
        stable_launcher = os.path.normcase(os.path.abspath(_stable_autostart_launcher()))
        if os.path.basename(command_path).lower().startswith("highnetautostart"):
            return command_path != stable_launcher
        return (
            os.path.basename(command_path).lower() == "start_vm.exe"
            and "--no-gui" in arguments.lower()
        )
    except Exception:
        return False


def _run_autostart_task():
    try:
        result = subprocess.run(
            ["schtasks", "/run", "/tn", AUTOSTART_TASK_NAME],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            creationflags=0x08000000,
        )
        if result.returncode != 0:
            print("[!] Could not start the repaired HighNet autostart task.")
    except Exception as exc:
        print(f"[!] Could not start the repaired HighNet autostart task: {exc}")


def _set_autostart_enabled(enabled):
    """
    Включает или отключает автозапуск VM при входе в Windows.
    Использует Планировщик заданий (задача с повышенными правами).
    """
    if sys.platform != "win32":
        return False, "Только Windows"
    runtime_dir = get_runtime_dir()
    bat_path = _autostart_bat_path()
    if enabled:
        # Invoke the Unicode executable directly; a cmd.exe BAT launcher can
        # corrupt Cyrillic profile paths under the active OEM code page.
        exe = sys.executable
        if getattr(sys, "frozen", False):
            try:
                autostart_launcher = _install_stable_autostart_launcher()
            except (OSError, RuntimeError) as exc:
                return False, str(exc)
            cmd_parts = [autostart_launcher]
        else:
            start_vm_py = os.path.join(_here, "start_vm.py")
            cmd_parts = [exe, start_vm_py, "--no-gui"]
        # Создать задачу: при входе в систему, с повышенными правами
        tr = subprocess.list2cmdline(cmd_parts)
        r = subprocess.run(
            [
                "schtasks", "/create", "/tn", AUTOSTART_TASK_NAME,
                "/tr", tr, "/sc", "onlogon", "/rl", "highest", "/f",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=0x08000000,
        )
        if r.returncode != 0:
            err = (r.stderr or b"").decode("utf-8", errors="replace").strip()
            return False, err or "Ошибка schtasks"
        try:
            _save_autostart_preference(True)
        except OSError as e:
            return False, str(e)
        return True, None
    else:
        r = subprocess.run(
            ["schtasks", "/delete", "/tn", AUTOSTART_TASK_NAME, "/f"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=0x08000000,
        )
        if r.returncode != 0 and _is_autostart_task_registered():
            err = (r.stderr or b"").decode("utf-8", errors="replace").strip()
            return False, err or "Ошибка удаления задачи"
        if os.path.isfile(bat_path):
            try:
                os.remove(bat_path)
            except Exception:
                pass
        try:
            _save_autostart_preference(False)
        except OSError as e:
            return False, str(e)
        return True, None


def _get_disk_limits(bundle_dir, disk_path, runtime_dir):
    cur_disk_gb = get_qcow2_virtual_size_gb(bundle_dir, disk_path)
    disk_resize_supported = cur_disk_gb is not None
    if cur_disk_gb is None:
        cur_disk_gb = max(1, int((os.path.getsize(disk_path) + (1024**3 - 1)) // (1024**3)))
    allocated_disk_gb = get_qcow2_actual_size_gb(bundle_dir, disk_path)
    if allocated_disk_gb is None:
        allocated_disk_gb = max(1, int((os.path.getsize(disk_path) + (1024**3 - 1)) // (1024**3)))
    du = shutil.disk_usage(os.path.dirname(disk_path))
    free_gb = du.free / (1024**3)
    # qcow2 virtual capacity is sparse: it must not be added to host free space.
    # Only already allocated bytes plus currently free host storage form the
    # safe physical budget for this VM disk.
    max_disk_gb = max(10, int(allocated_disk_gb + max(0, free_gb)))
    return {
        "cur_gb": cur_disk_gb,
        "allocated_gb": allocated_disk_gb,
        "max_gb": max_disk_gb,
        "free_gb_host": round(free_gb, 1),
        "resize_supported": disk_resize_supported,
        "over_budget": cur_disk_gb > max_disk_gb,
    }


def _launch_worker(runtime_dir, bundle_dir, disk_path, qemu_exe, profile):
    """Фоновый воркер запуска VM (аналог _launch_worker из show_app)."""
    q = _app_state["log_queue"]
    cancel = _app_state.get("launch_cancel")
    try:
        with vm_launch_lock(timeout=240):
            if cancel is not None and cancel.is_set():
                q.put("Запуск отменён")
                _app_state["launch_done"] = True
                return
            existing_proc, mode_text = find_running_qemu()
            if existing_proc is not None and existing_proc.poll() is None:
                if profile.get("allow_existing_qemu_attach", True) is False:
                    q.put(f"✗ VM уже запущена (PID={existing_proc.pid}); TUI не подключается к другой сессии")
                    _app_state["launch_done"] = True
                    return
                _attach_existing(runtime_dir, (existing_proc, mode_text))
                q.put(f"✓ Уже запущенная VM обнаружена (PID={existing_proc.pid}); подключились к ней")
                if _app_state.get("gpu_sharing"):
                    q.put("✓ GPU RPC уже работает; использую существующий сервис")
                else:
                    q.put("GPU RPC для уже работающей VM не перезапускался")
                _app_state["launch_done"] = True
                return

            rpc_info = {}
            if profile.get("gpu_sharing"):
                gpu_backend = "auto"
                q.put("Запускаем LUPINE и llama.cpp RPC GPU-серверы...")
                try:
                    rpc_proc, rpc_info, rpc_control = _start_gpu_services(bundle_dir, gpu_backend)
                except Exception as e:
                    # A legacy scheduled task may have won the race without
                    # using the new mutex. Give its QEMU time to become visible
                    # before reporting the occupied RPC resources as a failure.
                    existing = _wait_for_running_qemu(timeout=6)
                    if existing is not None:
                        if profile.get("allow_existing_qemu_attach", True) is False:
                            q.put(f"✗ VM уже запущена другой задачей (PID={existing[0].pid}); TUI не подключается к другой сессии")
                            _app_state["launch_done"] = True
                            return
                        _attach_existing(runtime_dir, existing)
                        q.put(f"✓ VM уже запущена другой задачей (PID={existing[0].pid}); подключились к ней")
                        _app_state["launch_done"] = True
                        return
                    q.put(f"✗ GPU RPC занят или не запустился: {e}")
                    _app_state["launch_done"] = True
                    return
                _app_state["rpc_proc"] = rpc_proc
                _app_state["rpc_info"] = rpc_info
                _app_state["rpc_control"] = rpc_control
                _app_state["gpu_sharing"] = True
                devices = rpc_info.get("devices") or []
                backend = rpc_info.get("backend", "GPU")
                q.put(f"✓ GPU RPC доступен ({backend}): {', '.join(devices)}")
                for service, details in (rpc_info.get("services") or {}).items():
                    service_name = "LUPINE" if service == "lupine" else "llama.cpp RPC"
                    if details.get("state") == "ready":
                        q.put(f"✓ {service_name}: {details.get('backend')} — {', '.join(details.get('devices') or [])}")
                    else:
                        q.put(f"⚠ {service_name} недоступен: {details.get('error', 'не найден совместимый GPU')}")
                if "lupine" in str(rpc_info.get("transport", "")):
                    q.put(f"LUPINE endpoint для VM: {rpc_info.get('client_address', '10.0.2.2:{}'.format(LUPINE_PORT))}")
                if "llama" in str(rpc_info.get("transport", "")):
                    q.put(f"TLS RPC-адаптер для VM: {rpc_info.get('bind_host', 'LAN')}:{RPC_ADAPTER_PORT}")
                    llama_address = (rpc_info.get("services") or {}).get("llama", {}).get("client_address", "127.0.0.1:50054")
                    q.put(f"RPC-адрес для VM: {llama_address}")

            q.put("Настраиваем диск...")
            try:
                resize_qcow2_if_needed(bundle_dir, disk_path, profile.get("disk_gb"))
                q.put("✓ Диск готов")
            except Exception as e:
                q.put(f"✗ Диск: {e}")
                _stop_gpu_services()
                _app_state["launch_done"] = True
                return

            if cancel is not None and cancel.is_set():
                _stop_gpu_services()
                _app_state["launch_done"] = True
                q.put("Запуск отменён")
                return

            q.put("Проверяем связь с сетью HighNet и готовим запуск QEMU...")
            qargs = ["-m", str(profile["ram_mb"]), "-smp", str(profile["cpu_cores"])]
            try:
                result = launch_vm(
                    qemu_exe, disk_path,
                    qemu_args=qargs,
                    gpu_sharing=bool(profile.get("gpu_sharing")),
                    gpu_backend=rpc_info.get("transport", "llama"),
                )
            except Exception as e:
                q.put(f"✗ QEMU: {e}")
                _stop_gpu_services()
                _app_state["launch_done"] = True
                return
            if result is None or result[0] is None:
                # If an older task raced us, QEMU's disk lock prevents a
                # second VM. Attach to the winner instead of leaving duplicate
                # RPC listeners behind.
                existing = _wait_for_running_qemu(timeout=6)
                _stop_gpu_services()
                if existing is not None:
                    _attach_existing(runtime_dir, existing)
                    q.put(f"✓ VM уже запущена другой задачей (PID={existing[0].pid}); подключились к ней")
                else:
                    detail = result[1] if result and len(result) > 1 else ""
                    if detail.startswith("LUKS authorization failed:"):
                        q.put(f"✗ Авторизация HighNet: {detail.split(':', 1)[1].strip()}")
                    else:
                        q.put(f"✗ QEMU не запустился: {detail}" if detail else "✗ QEMU не запустился")
                _app_state["launch_done"] = True
                return

            proc, vm_state = result
            if cancel is not None and cancel.is_set():
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                _stop_gpu_services()
                _app_state["launch_done"] = True
                q.put("Запуск отменён")
                return
            _app_state["proc"] = proc
            _app_state["vm_state"] = vm_state
            control = _app_state.get("rpc_control")
            if profile.get("gpu_sharing") and control is not None:
                pid_tmp = control["pid_file"] + ".tmp"
                with open(pid_tmp, "w", encoding="ascii") as pid_file:
                    pid_file.write(str(proc.pid))
                os.replace(pid_tmp, control["pid_file"])
            q.put(f"✓ QEMU запущен  PID={proc.pid}")
            q.put("VM запущена через QEMU user-mode NAT")
            _app_state["launch_done"] = True
    except TimeoutError as e:
        q.put(f"✗ Не удалось захватить запуск VM: {e}")
        _app_state["launch_done"] = True


def _wait_for_running_qemu(timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        existing_proc, mode_text = find_running_qemu()
        if existing_proc is not None and existing_proc.poll() is None:
            return existing_proc, mode_text
        time.sleep(0.25)
    return None


def _attach_existing(runtime_dir, existing=None):
    """Проверяем, не запущена ли уже VM; подхватываем процесс."""
    existing_proc, mode_text = existing or find_running_qemu()
    if existing_proc is None or existing_proc.poll() is not None:
        return
    vm_state = {
        "mode_text": mode_text,
        "vm_ip": None,
        "ip_scan_running": False,
    }
    _app_state["proc"] = existing_proc
    _app_state["vm_state"] = vm_state
    _app_state["launch_done"] = True

    sessions_dir = os.path.join(
        os.environ.get("LOCALAPPDATA", runtime_dir),
        "HighNet",
        "rpc-sessions",
    )
    try:
        session_dirs = os.listdir(sessions_dir)
    except OSError:
        return
    for session_name in session_dirs:
        control_dir = os.path.join(sessions_dir, session_name)
        state_path = os.path.join(control_dir, "state.json")
        pid_path = os.path.join(control_dir, "qemu.pid")
        try:
            with open(state_path, "r", encoding="utf-8") as state_file:
                rpc_info = json.load(state_file)
            with open(pid_path, "r", encoding="ascii") as pid_file:
                session_qemu_pid = int(pid_file.read().strip())
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        transport = rpc_info.get("transport", "llama")
        if (
            rpc_info.get("state") not in {"ready", "partial"}
            or session_qemu_pid != existing_proc.pid
            or ("llama" in transport and not rpc_info.get("bind_host"))
        ):
            continue
        control = {
            "pid_file": pid_path,
            "cancel_file": os.path.join(control_dir, "cancel"),
            "state_file": state_path,
            "directory": control_dir,
        }
        supervisor = _AttachedRpcSupervisor(control, rpc_info)
        if supervisor.poll() is None:
            control["proc"] = supervisor
            _app_state["rpc_proc"] = supervisor
            _app_state["rpc_control"] = control
            _app_state["rpc_info"] = rpc_info
            _app_state["gpu_sharing"] = True
            vm_state["gpu_sharing"] = True
            vm_state["gpu_backend"] = rpc_info.get("transport")
            vm_state["gpu_rpc_address"] = rpc_info.get("client_address")
            break


def create_app(static_dir=None, gui_token=None, allow_existing_qemu_attach=True):
    """Создаёт Flask-приложение. static_dir — путь к frontend/dist."""
    try:
        from flask import Flask, send_from_directory, request, jsonify
    except ImportError:
        raise SystemExit("Установите flask: pip install flask")

    app = Flask(__name__, static_folder=static_dir, static_url_path="")
    app.config["HIGHNET_GUI_TOKEN"] = gui_token or secrets.token_urlsafe(32)
    app.config["HIGHNET_ALLOW_EXISTING_QEMU_ATTACH"] = bool(allow_existing_qemu_attach)

    @app.before_request
    def protect_local_api():
        if not request.path.startswith("/api/"):
            return None

        host = request.host
        hostname = ""
        if host.startswith("[") and "]" in host:
            hostname = host[1:host.index("]")]
        else:
            hostname = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        if hostname.lower() not in {"127.0.0.1", "localhost", "::1"}:
            return jsonify({"error": "loopback Host required"}), 403

        origin = request.headers.get("Origin")
        if origin:
            try:
                parsed_origin = urlsplit(origin)
                origin_host = parsed_origin.hostname
            except ValueError:
                return jsonify({"error": "invalid Origin"}), 403
            if (
                parsed_origin.scheme != "http"
                or origin_host not in {"127.0.0.1", "localhost", "::1"}
                or parsed_origin.username
                or parsed_origin.password
            ):
                return jsonify({"error": "untrusted Origin"}), 403

        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            supplied = request.headers.get("X-HighNet-GUI-Token", "")
            expected = app.config["HIGHNET_GUI_TOKEN"]
            if not supplied or not hmac.compare_digest(supplied, expected):
                return jsonify({"error": "GUI authorization required"}), 403
        return None

    @app.after_request
    def secure_local_api(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
            resp.headers.pop("Access-Control-Allow-Origin", None)
            resp.headers.pop("Access-Control-Allow-Methods", None)
            resp.headers.pop("Access-Control-Allow-Headers", None)
        return resp

    @app.route("/api/session", methods=["GET"])
    def api_session():
        return jsonify({"token": app.config["HIGHNET_GUI_TOKEN"]})

    @app.route("/")
    def index():
        if static_dir and os.path.isdir(static_dir):
            return send_from_directory(static_dir, "index.html")
        return "<h1>HighNetwork</h1><p>Соберите фронтенд: cd frontend && npm run build</p>"

    @app.route("/<path:path>")
    def static_files(path):
        if static_dir and os.path.isdir(static_dir):
            return send_from_directory(static_dir, path)
        return "", 404

    # --- API ---

    @app.route("/api/language", methods=["GET", "POST"])
    def api_language():
        """Persist the UI language separately from the VM resource profile."""
        runtime_dir = get_runtime_dir()
        preference_path = os.path.join(runtime_dir, ".highnet_ui_preferences.json")
        if request.method == "GET":
            language = None
            try:
                with open(preference_path, "r", encoding="utf-8") as f:
                    value = json.load(f).get("language")
                if value in _SUPPORTED_LANGUAGES:
                    language = value
            except (OSError, ValueError, AttributeError):
                pass
            return jsonify({"language": language})

        data = request.get_json(silent=True) or {}
        language = data.get("language")
        if language not in _SUPPORTED_LANGUAGES:
            return jsonify({"ok": False, "error": "Unsupported language"}), 400
        os.makedirs(runtime_dir, exist_ok=True)
        try:
            with open(preference_path, "w", encoding="utf-8") as f:
                json.dump({"language": language}, f, ensure_ascii=False, indent=2)
        except OSError as e:
            return jsonify({"ok": False, "error": str(e)}), 500
        return jsonify({"ok": True})

    @app.route("/api/config", methods=["GET"])
    def api_config():
        runtime_dir = get_runtime_dir()
        bundle_dir = get_bundle_dir()
        disk_path = ensure_qcow2(runtime_dir)
        qemu_exe = os.path.join(bundle_dir, "qemu", "qemu-system-x86_64.exe")

        total_mb, avail_mb = get_host_memory_mb()
        cpu_total = os.cpu_count() or DEFAULT_CPU_CORES
        min_ram = DEFAULT_RAM_MB
        max_ram = max(min_ram, int((avail_mb * 0.9) // 256 * 256)) if avail_mb else min_ram
        min_cpu, max_cpu = 2, max(2, int(cpu_total))

        disk_lim = _get_disk_limits(bundle_dir, disk_path, runtime_dir)
        cur_gb = disk_lim["cur_gb"]
        max_disk_gb = disk_lim["max_gb"]
        last = load_last_profile(runtime_dir)
        init_ram = clamp_int(last.get("ram_mb", min_ram), min_ram, max_ram)
        init_cpu = clamp_int(last.get("cpu_cores", min_cpu), min_cpu, max_cpu)
        init_disk = cur_gb if disk_lim["over_budget"] else clamp_int(last.get("disk_gb", cur_gb), 10, max_disk_gb)

        return jsonify({
            "gpu_compatibility": _gpu_compatibility_report(bundle_dir),
            "host": {
                "total_ram_mb": total_mb,
                "avail_ram_mb": avail_mb,
                "cpu_cores": max_cpu,
            },
            "limits": {
                "ram_mb": {"min": min_ram, "max": max_ram},
                "cpu_cores": {"min": min_cpu, "max": max_cpu},
                "disk_gb": {"min": 10, "max": max_disk_gb},
            },
            "last": {
                "ram_mb": init_ram,
                "cpu_cores": init_cpu,
                "disk_gb": init_disk,
                "gpu_sharing": bool(last.get("gpu_sharing", False)),
                "gpu_backend": last.get("gpu_backend") if last.get("gpu_backend") in {"lupine", "llama"} else "lupine",
            },
            "disk": {
                "cur_gb": cur_gb,
                "allocated_gb": disk_lim["allocated_gb"],
                "over_budget": disk_lim["over_budget"],
                "resize_supported": disk_lim["resize_supported"],
                "free_gb_host": disk_lim["free_gb_host"],
            },
        })

    @app.route("/api/profile", methods=["POST"])
    def api_save_profile():
        """Persist the setup screen selections as they change, not only on VM start."""
        data = request.get_json(silent=True) or {}
        runtime_dir = get_runtime_dir()
        bundle_dir = get_bundle_dir()
        disk_path = ensure_qcow2(runtime_dir)
        disk_lim = _get_disk_limits(bundle_dir, disk_path, runtime_dir)

        _, avail_mb = get_host_memory_mb()
        min_ram = DEFAULT_RAM_MB
        max_ram = max(min_ram, int((avail_mb * 0.9) // 256 * 256)) if avail_mb else min_ram
        ram = clamp_int(data.get("ram_mb", min_ram), min_ram, max_ram)
        cpu = clamp_int(data.get("cpu_cores", DEFAULT_CPU_CORES), 2, max(2, os.cpu_count() or DEFAULT_CPU_CORES))
        disk = (
            (
                disk_lim["cur_gb"] if disk_lim["over_budget"]
                else clamp_int(data.get("disk_gb", disk_lim["cur_gb"]), 10, disk_lim["max_gb"])
            )
            if disk_lim["resize_supported"] else disk_lim["cur_gb"]
        )
        previous = load_last_profile(runtime_dir)
        requested_backend = data.get("gpu_backend", previous.get("gpu_backend", "lupine"))
        save_last_profile(runtime_dir, {
            "ram_mb": ram,
            "cpu_cores": cpu,
            "disk_gb": disk,
            "gpu_sharing": data.get("gpu_sharing") is True,
            "gpu_backend": requested_backend if requested_backend in {"lupine", "llama"} else "lupine",
            **({"vm_ip": previous["vm_ip"]} if previous.get("vm_ip") else {}),
        })
        return jsonify({"ok": True})

    @app.route("/api/start", methods=["POST"])
    def api_start():
        if _app_state["proc"] is not None and _app_state["proc"].poll() is None:
            return jsonify({"ok": False, "error": "VM уже запущена"}), 400
        if not _app_state.get("launch_done", True):
            return jsonify({"ok": False, "error": "Запуск VM уже выполняется"}), 409

        data = request.get_json() or {}
        runtime_dir = get_runtime_dir()
        bundle_dir = get_bundle_dir()
        profile_gpu_sharing = data.get("gpu_sharing") is True
        if profile_gpu_sharing:
            compatibility = _gpu_compatibility_report(bundle_dir)
            if not compatibility["can_start"]:
                reasons = []
                for name, result in compatibility["backends"].items():
                    reason = result.get("reason")
                    if reason:
                        reasons.append(f"{name}: {reason}")
                    for backend_name, backend_result in (result.get("backends") or {}).items():
                        if backend_result.get("reason"):
                            reasons.append(f"{name}/{backend_name}: {backend_result['reason']}")
                message = "GPU sharing unavailable: " + ("; ".join(reasons) or "No compatible GPU backend was detected.")
                return jsonify({"ok": False, "error": message, "gpu_compatibility": compatibility}), 409
        disk_path = ensure_qcow2(runtime_dir)
        qemu_exe = os.path.join(bundle_dir, "qemu", "qemu-system-x86_64.exe")
        disk_lim = _get_disk_limits(bundle_dir, disk_path, runtime_dir)
        cur_gb = disk_lim["cur_gb"]
        max_disk_gb = disk_lim["max_gb"]

        _, avail_mb = get_host_memory_mb()
        max_ram = max(DEFAULT_RAM_MB, int((avail_mb * 0.9) // 256 * 256)) if avail_mb else DEFAULT_RAM_MB
        ram = clamp_int(data.get("ram_mb", DEFAULT_RAM_MB), DEFAULT_RAM_MB, max_ram)
        cpu = clamp_int(data.get("cpu_cores", DEFAULT_CPU_CORES), 2, max(2, os.cpu_count() or DEFAULT_CPU_CORES))
        disk = (
            cur_gb if disk_lim["over_budget"]
            else clamp_int(data.get("disk_gb", cur_gb), 10, max_disk_gb)
        ) if disk_lim["resize_supported"] else cur_gb

        profile = {"ram_mb": ram, "cpu_cores": cpu, "disk_gb": disk if disk_lim["resize_supported"] else None}
        profile["gpu_sharing"] = profile_gpu_sharing
        profile["allow_existing_qemu_attach"] = app.config["HIGHNET_ALLOW_EXISTING_QEMU_ATTACH"]
        previous = load_last_profile(runtime_dir)
        requested_backend = data.get("gpu_backend", previous.get("gpu_backend", "lupine"))
        profile["gpu_backend"] = requested_backend if requested_backend in {"lupine", "llama"} else "lupine"
        save_last_profile(runtime_dir, {
            "ram_mb": ram,
            "cpu_cores": cpu,
            "disk_gb": disk or cur_gb,
            "gpu_sharing": profile["gpu_sharing"],
            "gpu_backend": profile["gpu_backend"],
            **({"vm_ip": previous["vm_ip"]} if previous.get("vm_ip") else {}),
        })

        _app_state["launch_log"] = []
        _app_state["launch_done"] = False
        _app_state["launch_cancel"] = threading.Event()
        _app_state["proc"] = None
        _app_state["vm_state"] = None
        _app_state["rpc_proc"] = None
        _app_state["rpc_info"] = None
        _app_state["rpc_control"] = None
        _app_state["gpu_sharing"] = False
        while not _app_state["log_queue"].empty():
            try:
                _app_state["log_queue"].get_nowait()
            except Exception:
                break

        t = threading.Thread(
            target=_launch_worker,
            args=(runtime_dir, bundle_dir, disk_path, qemu_exe, profile),
            daemon=True,
        )
        t.start()
        return jsonify({"ok": True})

    @app.route("/api/stop", methods=["POST"])
    def api_stop():
        cancel = _app_state.get("launch_cancel")
        if cancel is not None:
            cancel.set()
        proc = _app_state.get("proc")
        try:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                for _ in range(20):
                    if proc.poll() is not None:
                        break
                    time.sleep(0.3)
                if proc.poll() is None:
                    proc.kill()
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500
        _stop_gpu_services()
        _app_state["proc"] = None
        _app_state["vm_state"] = None
        _app_state["launch_cancel"] = None
        return jsonify({"ok": True})

    @app.route("/api/status", methods=["GET"])
    def api_status():
        # Подтягиваем логи из очереди в launch_log
        while True:
            try:
                msg = _app_state["log_queue"].get_nowait()
                _app_state["launch_log"].append(msg)
            except Exception:
                break

        proc = _app_state.get("proc")
        vm_st = _app_state.get("vm_state") or {}

        if proc is not None and proc.poll() is not None:
            _app_state["proc"] = None
            _app_state["vm_state"] = None
            proc = None
            vm_st = {}

        running = proc is not None and proc.poll() is None

        # A TUI can come online just after autostart has created QEMU but
        # before the RPC supervisor's qemu.pid marker is visible. Retry the
        # association on status polls instead of leaving GPU marked OFF.
        if running and not _app_state.get("gpu_sharing"):
            _attach_existing(
                get_runtime_dir(),
                (proc, vm_st.get("mode_text", "—")),
            )
            proc = _app_state.get("proc")
            vm_st = _app_state.get("vm_state") or {}
            running = proc is not None and proc.poll() is None

        rpc_proc = _app_state.get("rpc_proc")
        rpc_control = _app_state.get("rpc_control") or {}
        state_file = rpc_control.get("state_file")
        if rpc_proc is not None and state_file:
            try:
                with open(state_file, "r", encoding="utf-8") as state_handle:
                    latest_rpc_state = json.load(state_handle)
                if latest_rpc_state.get("state") in {"ready", "partial", "restarting", "error"}:
                    _app_state["rpc_info"] = latest_rpc_state
            except (OSError, ValueError):
                pass
        if not running and _app_state.get("launch_done", True) and rpc_proc is not None:
            _stop_gpu_services()

        gpu_rpc_active = bool(
            _app_state.get("gpu_sharing")
            and rpc_proc
            and rpc_proc.poll() is None
            and _app_state.get("rpc_info") is not None
            and (_app_state.get("rpc_info") or {}).get("state") in {"ready", "partial"}
        )
        rpc_info = _app_state.get("rpc_info") or {}
        gpu_services = rpc_info.get("services")
        if gpu_rpc_active and not gpu_services:
            # Older/single-backend sessions do not publish a services map.
            # Still report both named services so the UI never mistakes a
            # missing detail map for "no backend active".
            transport_names = set(str(rpc_info.get("transport", "")).split("+"))
            gpu_services = {
                name: (
                    {
                        "state": "ready",
                        "backend": rpc_info.get("backend", name),
                        "devices": rpc_info.get("devices", []),
                        "server_pid": rpc_info.get("server_pid"),
                        "client_address": rpc_info.get("client_address"),
                    }
                    if name in transport_names
                    else {
                        "state": "unavailable",
                        "backend": "llama.cpp RPC" if name == "llama" else "LUPINE",
                        "devices": [],
                        "error": "Not started in this RPC session.",
                    }
                )
                for name in ("lupine", "llama")
            }
        out = {
            "running": running,
            "launch_done": _app_state.get("launch_done", True),
            "log": list(_app_state.get("launch_log", [])),
            "gpu_sharing": gpu_rpc_active,
            "gpu_rpc_address": (
                (_app_state.get("rpc_info") or {}).get("client_address")
                or vm_st.get("gpu_rpc_address")
                if gpu_rpc_active else None
            ),
            "gpu_backend": (_app_state.get("rpc_info") or {}).get("backend") if gpu_rpc_active else None,
            "gpu_transport": (_app_state.get("rpc_info") or {}).get("transport") if gpu_rpc_active else None,
            "gpu_services": gpu_services if gpu_rpc_active else None,
            "gpu_server_ready": gpu_rpc_active,
            "gpu_client_connected": (
                bool((_app_state.get("rpc_info") or {}).get("client_connected"))
                if "lupine" in str((_app_state.get("rpc_info") or {}).get("transport", ""))
                else False
            ),
            "gpu_host_devices": query_host_gpu_metrics() if gpu_rpc_active else [],
        }
        if running:
            out["pid"] = proc.pid
            out["mode_text"] = vm_st.get("mode_text", "—")
            out["ssh_host_port"] = vm_st.get("ssh_host_port", 2222)
        return jsonify(out)

    @app.route("/api/device-status", methods=["GET"])
    def api_device_status():
        """Прокси к порту 3004, проброшенному QEMU на localhost."""
        try:
            data = fetch_vm_device_status_json("127.0.0.1", timeout=4)
            data["available"] = True
            return jsonify(data)
        except PermissionError:
            return jsonify({"available": False, "reason": "auth_required"})
        except Exception:
            return jsonify({"available": False, "reason": "unreachable"}), 200

    @app.route("/api/notify-vm-ready", methods=["POST"])
    def api_notify_vm_ready():
        """Отправляет системное уведомление Windows о готовности VM (вызывается с фронта)."""
        data = request.get_json(silent=True) or {}
        title = str(data.get("title") or "HighNetwork")[:80]
        body = str(data.get("body") or "VM запущена и готова к работе.")[:240]
        def send():
            _show_windows_notification(title, body)
        threading.Thread(target=send, daemon=True).start()
        return jsonify({"ok": True})

    @app.route("/api/autostart", methods=["GET"])
    def api_autostart_get():
        """Статус автозагрузки VM при входе в Windows (задача в Планировщике заданий)."""
        return jsonify({"enabled": _get_autostart_enabled()})

    @app.route("/api/autostart", methods=["POST"])
    def api_autostart_set():
        """Включить или отключить автозагрузку VM при входе в Windows."""
        data = request.get_json() or {}
        enabled = data.get("enabled", False)
        ok, err = _set_autostart_enabled(bool(enabled))
        if not ok:
            return jsonify({"ok": False, "error": err or "Ошибка"}), 500
        return jsonify({"ok": True, "enabled": _get_autostart_enabled()})

    return app


def run_server(host="127.0.0.1", port=8765, static_dir=None, allow_existing_qemu_attach=True):
    """Запускает сервер в потоке. Возвращает URL и поток."""
    if static_dir is None:
        static_dir = os.path.join(_here, "frontend", "dist")
    app = create_app(static_dir=static_dir, allow_existing_qemu_attach=allow_existing_qemu_attach)

    # Keep an enabled user preference durable if Windows removed the task.
    try:
        _repair_autostart_task()
    except Exception as exc:
        print(f"[!] Autostart task reconciliation failed: {exc}")

    # GUI mode can reattach to an existing VM; standalone UI modes can forbid
    # attaching to a session owned by a different frontend.
    if allow_existing_qemu_attach:
        try:
            _attach_existing(get_runtime_dir())
        except Exception:
            pass

    def run():
        app.run(host=host, port=port, threaded=True, use_reloader=False)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    # Даём серверу подняться
    time.sleep(0.5)
    return f"http://{host}:{port}", t
