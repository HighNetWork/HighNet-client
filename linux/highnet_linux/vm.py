from __future__ import annotations

import json
import fcntl
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from .identity import decrypt_luks_password, load_or_issue_certificate, sign_device_request
from .image import DEFAULT_NODE_API_URL, ensure_image
from .paths import config_dir, data_dir, ensure_directories, qcow2_path
from . import rpc

DEFAULT_RAM_MB = 2048
DEFAULT_CPU_CORES = 2
VM_MAC = "52:54:00:12:34:56"
SSH_PORT = 22222
_GPU_METRICS_CACHE: dict[str, object] = {"at": 0.0, "devices": []}


def _spawn_qemu_with_accel_fallback(
    command: list[str], accel_name: str, startup_timeout: float = 0.5,
) -> tuple[subprocess.Popen, str, bool]:
    """Retry a failed macOS HVF launch with portable TCG emulation."""
    def spawn(candidate: list[str]) -> tuple[subprocess.Popen, str | None]:
        proc = subprocess.Popen(
            candidate, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, start_new_session=True,
        )
        try:
            proc.wait(timeout=startup_timeout)
        except subprocess.TimeoutExpired:
            return proc, None
        details = proc.stderr.read().decode("utf-8", "replace")[-2000:] if proc.stderr else ""
        return proc, details

    proc, details = spawn(command)
    if details is None:
        return proc, accel_name, False
    lower_details = details.lower()
    if accel_name.lower() == "hvf" and ("hvf" in lower_details or "hypervisor" in lower_details):
        fallback = list(command)
        try:
            accel_index = fallback.index("-accel")
            fallback[accel_index + 1] = "tcg"
        except (ValueError, IndexError):
            raise RuntimeError(f"QEMU exited during startup: {details}") from None
        fallback_proc, fallback_details = spawn(fallback)
        if fallback_details is None:
            return fallback_proc, "tcg", True
        raise RuntimeError(f"QEMU exited during TCG fallback: {fallback_details}")
    raise RuntimeError(f"QEMU exited during startup: {details}")


def _bounded_int(value: object, default: int, minimum: int, maximum: int) -> int:
    """Return a safe integer from saved or API-provided profile data."""
    if isinstance(value, bool):
        value = default
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        parsed = default
    return max(minimum, min(maximum, parsed))


def query_host_gpu_metrics(cache_seconds: float = 1.0) -> list[dict[str, object]]:
    """Best-effort NVIDIA host telemetry, matching the Windows status shape."""
    now = time.monotonic()
    if now - float(_GPU_METRICS_CACHE["at"]) < cache_seconds:
        return list(_GPU_METRICS_CACHE["devices"])
    command = [
        "nvidia-smi",
        "--query-gpu=name,driver_version,compute_cap,memory.total,memory.used,utilization.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    devices = []
    if completed.returncode == 0:
        for line in completed.stdout.splitlines():
            fields = [item.strip() for item in line.split(",")]
            if len(fields) != 6:
                continue
            name, driver, capability, total, used, utilization = fields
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


class VmManager:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.process: subprocess.Popen | None = None
        self.worker: threading.Thread | None = None
        self.launch_done = True
        self.log: list[str] = []
        self.mode_text = "QEMU user-mode NAT"
        self.credentials = None
        self.rpc_process: subprocess.Popen | None = None
        self.gpu_devices: list[dict] = []
        self.gpu_backend: str | None = None
        self.gpu_port: int | None = None
        self.stop_requested = False

    @staticmethod
    def qemu_path() -> str | None:
        return VmManager._find_qemu_tool("qemu-system-x86_64") or VmManager._find_qemu_tool("qemu-system-x86_64-spice")

    @staticmethod
    def qemu_img_path() -> str | None:
        return VmManager._find_qemu_tool("qemu-img")

    @staticmethod
    def _find_qemu_tool(name: str) -> str | None:
        if sys.platform == "darwin":
            bundle_roots = []
            bundle_root = getattr(sys, "_MEIPASS", None)
            if bundle_root:
                bundle_roots.append(Path(bundle_root))
            executable_parent = Path(sys.executable).resolve().parent
            bundle_roots.extend((executable_parent.parent / "Resources", executable_parent.parent / "Frameworks"))
            for root in bundle_roots:
                bundled = root / "qemu" / "bin" / name
                if bundled.is_file() and os.access(bundled, os.X_OK):
                    return str(bundled)
        found = shutil.which(name)
        if found:
            return found
        if sys.platform == "darwin":
            for prefix in ("/opt/local/bin", "/opt/homebrew/bin", "/usr/local/bin"):
                candidate = f"{prefix}/{name}"
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                    return candidate
        return None

    @classmethod
    def qemu_available(cls) -> bool:
        return bool(cls.qemu_path() and cls.qemu_img_path())

    def config(self) -> dict:
        ensure_directories()
        total_mb = 0
        available_mb = 0
        if sys.platform == "darwin":
            try:
                result = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5, check=True)
                total_mb = int(result.stdout.strip()) // (1024 * 1024)
                page_size = int(subprocess.run(["/usr/sbin/sysctl", "-n", "hw.pagesize"], capture_output=True, text=True, timeout=5, check=True).stdout.strip())
                vm_stat = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=5, check=True).stdout
                free_pages = sum(
                    int(match.group(1))
                    for line in vm_stat.splitlines()
                    if (match := re.match(r"Pages (?:free|inactive|speculative):\s+(\d+)", line))
                )
                available_mb = free_pages * page_size // (1024 * 1024)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        else:
            try:
                for line in Path("/proc/meminfo").read_text().splitlines():
                    key, value = line.split(":", 1)
                    if key == "MemTotal":
                        total_mb = int(value.strip().split()[0]) // 1024
                    elif key == "MemAvailable":
                        available_mb = int(value.strip().split()[0]) // 1024
            except (OSError, ValueError):
                pass
        cores = os.cpu_count() or DEFAULT_CPU_CORES
        min_ram = DEFAULT_RAM_MB
        max_ram = max(min_ram, (int(available_mb * .9) // 256) * 256)
        image = qcow2_path()
        qemu_img = self.qemu_img_path()
        virtual_bytes = actual_bytes = 0
        if image.is_file() and qemu_img:
            try:
                result = subprocess.run([qemu_img, "info", "--output=json", str(image)], capture_output=True, check=True, timeout=15)
                info = json.loads(result.stdout)
                virtual_bytes = int(info.get("virtual-size", 0))
                actual_bytes = int(info.get("actual-size", image.stat().st_size))
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        free_bytes = shutil.disk_usage(image.parent if image.parent.exists() else data_dir()).free
        current_gb = (virtual_bytes + (1 << 30) - 1) // (1 << 30) if virtual_bytes else 10
        allocated_gb = (actual_bytes + (1 << 30) - 1) // (1 << 30) if actual_bytes else 0
        free_gb = free_bytes // (1 << 30)
        max_disk = max(10, current_gb + free_gb)
        profile = self.load_profile()
        gpu = rpc.probe()
        backend_probes = gpu.get("backends", {})
        supported_backends = ("metal",) if sys.platform == "darwin" else ("cuda", "vulkan")
        selected_key = next((name for name in supported_backends if backend_probes.get(name, {}).get("state") == "candidate"), None)
        selected = selected_key.upper() if selected_key else None
        selected_probe = backend_probes.get(selected_key or "", {})
        lupine_probe = backend_probes.get("lupine", {})
        llama_backend = {
            "state": "candidate" if selected else "unavailable",
            "selected_backend": selected,
            "devices": selected_probe.get("devices", []),
            "excluded_devices": [],
            "reason": None if selected else "; ".join(
                f"{item.get('name', key.upper())}: {item.get('reason')}"
                for key, item in gpu.get("backends", {}).items() if item.get("reason")
            ) or ("No Metal GPU was detected." if sys.platform == "darwin" else "No compatible CUDA or Vulkan GPU was detected."),
            "backends": {
                key: {field: value.get(field) for field in ("state", "reason", "devices", "diagnostics", "runtime", "warning") if field in value}
                for key, value in backend_probes.items() if key != "lupine"
            },
        }
        lupine_public = {field: lupine_probe.get(field) for field in ("name", "state", "devices", "excluded_devices", "reason", "diagnostics", "runtime") if field in lupine_probe}
        gpu_sharing_available = bool(selected or lupine_probe.get("state") == "candidate")
        profile_backend = profile.get("gpu_backend", "llama" if sys.platform == "darwin" else "lupine")
        if not isinstance(profile_backend, str) or profile_backend not in {"llama", "lupine", "auto"}:
            profile_backend = "llama"
        if sys.platform == "darwin" and profile_backend == "lupine":
            profile_backend = "llama"
        last_ram = _bounded_int(profile.get("ram_mb"), min_ram, min_ram, max_ram)
        last_cpu = _bounded_int(profile.get("cpu_cores"), DEFAULT_CPU_CORES, 2, max(2, cores))
        last_disk = _bounded_int(profile.get("disk_gb"), current_gb, current_gb, max_disk)
        return {
            "host": {"total_ram_mb": total_mb, "avail_ram_mb": available_mb, "cpu_cores": cores},
            "limits": {"ram_mb": {"min": min_ram, "max": max_ram}, "cpu_cores": {"min": 2, "max": max(2, cores)}, "disk_gb": {"min": 10, "max": max_disk}},
            "last": {"ram_mb": last_ram, "cpu_cores": last_cpu, "disk_gb": last_disk, "gpu_sharing": profile.get("gpu_sharing") is True, "gpu_backend": profile_backend},
            "disk": {"cur_gb": current_gb, "allocated_gb": allocated_gb, "over_budget": False, "resize_supported": bool(qemu_img), "free_gb_host": free_gb},
            "gpu_compatibility": {
                "can_start": gpu_sharing_available,
                "state": "candidate" if gpu_sharing_available else "unavailable",
                "backends": {"lupine": lupine_public, "llama": llama_backend},
            },
            "linux": {"qemu_available": self.qemu_available(), "kvm_available": os.access("/dev/kvm", os.R_OK | os.W_OK), "image_path": str(image), "image_available": image.is_file()},
            "host_os": sys.platform,
        }

    def load_profile(self) -> dict:
        try:
            value = json.loads((data_dir() / "profile.json").read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_profile(self, value: dict) -> None:
        data_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
        path = data_dir() / "profile.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
        os.chmod(temp, 0o600)
        os.replace(temp, path)

    def status(self) -> dict:
        with self.lock:
            proc = self.process
            if proc is not None and proc.poll() is not None:
                self.process = None
                proc = None
            pid = proc.pid if proc else self._pid_from_file()
            if proc is None and pid is not None and not self._pid_alive(pid):
                self._pid_file().unlink(missing_ok=True)
                pid = None
            logs = list(self.log[-500:])
            if not logs:
                try:
                    logs = self._log_path().read_text(encoding="utf-8").splitlines()[-500:]
                except OSError:
                    pass
            gpu_active = self.rpc_process is not None and self.rpc_process.poll() is None
            gpu_address = f"{rpc.GUEST_RPC_HOST}:{self.gpu_port}" if gpu_active and self.gpu_port else None
            return {
                "running": pid is not None, "launch_done": self.launch_done,
                "log": logs, "pid": pid, "mode_text": self.mode_text,
                "gpu_sharing": gpu_active,
                "gpu_rpc_address": gpu_address,
                "gpu_backend": self.gpu_backend if gpu_active else None,
                "gpu_transport": "lupine" if gpu_active and self.gpu_backend and self.gpu_backend.startswith("LUPINE") else "llama" if gpu_active else None,
                "gpu_services": ({("lupine" if self.gpu_backend and self.gpu_backend.startswith("LUPINE") else "llama"): {"state": "ready", "backend": self.gpu_backend or "llama.cpp RPC", "devices": [item["name"] for item in self.gpu_devices], "client_address": gpu_address}} if gpu_active else {}),
                "gpu_server_ready": gpu_active,
                "gpu_host_devices": query_host_gpu_metrics() if gpu_active else [],
            }

    @staticmethod
    def _pid_file() -> Path:
        return data_dir() / "qemu.pid"

    @staticmethod
    def _log_path() -> Path:
        return data_dir() / "launch.log"

    @classmethod
    def _pid_from_file(cls) -> int | None:
        try:
            return int(cls._pid_file().read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            return None

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            if sys.platform == "darwin":
                command = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=3, check=True).stdout
                return "qemu-system-x86_64" in command and "highnet-linux" in command
            command = Path(f"/proc/{pid}/cmdline").read_bytes()
            return b"qemu-system-x86_64" in command and b"highnet-linux" in command
        except (OSError, ProcessLookupError, subprocess.SubprocessError):
            return False

    def start(self, profile: dict) -> tuple[bool, str | None]:
        with self.lock:
            if self.process is not None and self.process.poll() is None:
                return False, "VM is already running"
            existing_pid = self._pid_from_file()
            if existing_pid is not None and self._pid_alive(existing_pid):
                return False, f"VM is already running (PID {existing_pid})"
            if not self.launch_done:
                return False, "VM launch is already in progress"
            config = self.config()
            requested_backend = profile.get("gpu_backend", "llama" if sys.platform == "darwin" else "lupine")
            if sys.platform == "darwin" and requested_backend == "lupine":
                requested_backend = "llama"
            choices = config["gpu_compatibility"]["backends"]
            backend_ready = choices.get("lupine", {}).get("state") == "candidate" if requested_backend == "lupine" else choices.get("llama", {}).get("state") == "candidate" if requested_backend == "llama" else config["gpu_compatibility"]["can_start"]
            if profile.get("gpu_sharing") is True and not backend_ready and sys.platform != "darwin":
                reasons = [value.get("reason") for value in choices.values() if value.get("reason")]
                return False, "GPU sharing is unavailable: " + "; ".join(reasons)
            if not config["linux"]["qemu_available"]:
                if sys.platform == "darwin":
                    return False, "Bundled QEMU is missing; reinstall HighNet or run bin/install-qemu.sh"
                return False, "QEMU is missing; install qemu-system-x86 and qemu-utils"
            image = qcow2_path()
            ram = _bounded_int(profile.get("ram_mb"), DEFAULT_RAM_MB, DEFAULT_RAM_MB, config["limits"]["ram_mb"]["max"])
            cpu = _bounded_int(profile.get("cpu_cores"), DEFAULT_CPU_CORES, 2, config["limits"]["cpu_cores"]["max"])
            disk = _bounded_int(profile.get("disk_gb"), config["disk"]["cur_gb"], config["disk"]["cur_gb"], config["limits"]["disk_gb"]["max"])
            if config["disk"]["resize_supported"] and disk > config["disk"]["cur_gb"]:
                subprocess.run([self.qemu_img_path(), "resize", str(image), f"{disk}G"], check=True, capture_output=True, timeout=60)
            gpu_sharing = profile.get("gpu_sharing") is True and backend_ready
            gpu_backend = profile.get("gpu_backend", "llama" if sys.platform == "darwin" else "lupine")
            if gpu_backend not in {"auto", "llama", "lupine"}:
                gpu_backend = "llama"
            if sys.platform == "darwin" and gpu_backend == "lupine":
                gpu_backend = "llama"
            self.save_profile({"ram_mb": ram, "cpu_cores": cpu, "disk_gb": disk, "gpu_sharing": gpu_sharing, "gpu_backend": gpu_backend})
            self.log.clear()
            if profile.get("gpu_sharing") is True and not gpu_sharing:
                self._append("Optional GPU sharing is unavailable; continuing with the base VM without GPU sharing.")
            self.launch_done = False
            self.stop_requested = False
            self.worker = threading.Thread(target=self._launch, args=(ram, cpu, image, disk, gpu_sharing, gpu_backend), daemon=True)
            self.worker.start()
            return True, None

    def _append(self, text: str) -> None:
        with self.lock:
            self.log.append(text)
            self.log = self.log[-500:]
            try:
                path = self._log_path()
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with path.open("a", encoding="utf-8") as target:
                    target.write(text.replace("\n", " ") + "\n")
                if path.stat().st_size > 1024 * 1024:
                    lines = path.read_text(encoding="utf-8").splitlines()[-500:]
                    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                os.chmod(path, 0o600)
            except OSError:
                pass

    def _unlock_credential(self) -> bytearray:
        api_url = os.environ.get("HIGHNET_NODE_API_URL", DEFAULT_NODE_API_URL).rstrip("/")
        if not api_url:
            raise RuntimeError("HIGHNET_NODE_API_URL is not configured")
        parsed = urlsplit(api_url)
        if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}):
            raise RuntimeError("HighNet network service must use HTTPS except on loopback")
        pin = os.environ.get("HIGHNET_DEVICE_CA_SHA256", "").strip()
        self.credentials = load_or_issue_certificate(api_url, expected_ca_sha256=pin or None)
        body = b"{}"
        path = "/v1/unlock"
        headers = sign_device_request(self.credentials, "POST", path, int(time.time()), secrets.token_urlsafe(24), body)
        headers.update({"Content-Type": "application/json", "Cache-Control": "no-store"})
        request = urllib.request.Request(api_url + path, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.loads(response.read().decode("utf-8"))
        encrypted = payload.get("encrypted_luks_password")
        if not isinstance(encrypted, str) or not encrypted:
            raise RuntimeError("HighNet network service returned no encrypted LUKS credential")
        return decrypt_luks_password(self.credentials, encrypted)

    @staticmethod
    def _send_password(monitor_path: Path, password: bytearray) -> None:
        qcodes = {" ": "spc", "-": "minus", "_": "shift-minus", ".": "dot", ",": "comma", "/": "slash", "\\": "backslash", "'": "apostrophe", '"': "shift-apostrophe", ":": "shift-semicolon", ";": "semicolon", "=": "equal", "+": "shift-equal", "[": "bracket_left", "]": "bracket_right", "!": "shift-1", "@": "shift-2", "#": "shift-3", "$": "shift-4", "%": "shift-5", "^": "shift-6", "&": "shift-7", "*": "shift-8", "(": "shift-9", ")": "shift-0"}
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(2)
            conn.connect(str(monitor_path))
            conn.recv(4096)
            for value in password.decode("utf-8"):
                if value.isascii() and value.isalpha():
                    code = ("shift-" if value.isupper() else "") + value.lower()
                elif value.isascii() and value.isdigit():
                    code = value
                else:
                    code = qcodes.get(value)
                if not code:
                    raise RuntimeError("LUKS password contains a character unsupported by QEMU monitor input")
                conn.sendall(f"sendkey {code}\n".encode("ascii"))
                try:
                    conn.recv(256)
                except socket.timeout:
                    pass
                time.sleep(0.08)
            time.sleep(0.2)
            for code in ("ret", "kp_enter"):
                conn.sendall(f"sendkey {code}\n".encode("ascii"))
                try:
                    conn.recv(256)
                except socket.timeout:
                    pass
                time.sleep(0.1)

    @staticmethod
    def _netdev(gpu_sharing: bool, gpu_backend: str = "llama") -> str:
        options = [
            "hostfwd=tcp:127.0.0.1:22222-:22",
            "hostfwd=tcp:127.0.0.1:8388-:8388",
            "hostfwd=udp:127.0.0.1:8388-:8388",
            "hostfwd=tcp:127.0.0.1:2377-:2377",
            "hostfwd=tcp:127.0.0.1:7946-:7946",
            "hostfwd=udp:127.0.0.1:7946-:7946",
            "hostfwd=udp:127.0.0.1:4789-:4789",
            "hostfwd=tcp:127.0.0.1:3004-:3004",
        ]
        if gpu_sharing:
            # SLIRP exposes the host loopback RPC service to this VM only.
            port = rpc.LUPINE_PORT if gpu_backend == "lupine" else rpc.RPC_PORT
            options.append(f"guestfwd=tcp:{rpc.GUEST_RPC_HOST}:{port}-tcp:{rpc.RPC_HOST}:{port}")
        return "user,id=net0," + ",".join(options)

    def _launch(self, ram: int, cpu: int, image: Path, disk: int, gpu_sharing: bool = False, gpu_backend: str = "llama") -> None:
        monitor = data_dir() / "qemu-monitor.sock"
        lock_file = None
        password = None
        try:
            monitor.unlink(missing_ok=True)
            if not image.is_file():
                self._append("Downloading and verifying the authorized QCOW2 image…")
                image = ensure_image()
            if self.qemu_img_path() and disk > 0:
                info_result = subprocess.run([self.qemu_img_path(), "info", "--output=json", str(image)], capture_output=True, check=True, timeout=20)
                virtual_size = int(json.loads(info_result.stdout).get("virtual-size", 0))
                target_size = disk * (1 << 30)
                if target_size > virtual_size:
                    subprocess.run([self.qemu_img_path(), "resize", str(image), f"{disk}G"], check=True, capture_output=True, timeout=60)
            self._append("Requesting the device-authorized LUKS unlock credential…")
            password = self._unlock_credential()
            if gpu_sharing:
                self._append("Starting llama.cpp GPU RPC server on loopback…")
                self.rpc_process, self.gpu_backend, self.gpu_devices = rpc.start(data_dir() / "llama-rpc.log", backend=gpu_backend)
                self.gpu_port = rpc.port_for_backend(self.gpu_backend)
                self._append(f"{self.gpu_backend} ready for guest at {rpc.GUEST_RPC_HOST}:{self.gpu_port}: " + ", ".join(item["name"] for item in self.gpu_devices))
            qemu = self.qemu_path()
            if not qemu:
                raise RuntimeError("QEMU disappeared before launch")
            selected_backend = "lupine" if self.gpu_backend and self.gpu_backend.startswith("LUPINE") else "llama"
            netdev = self._netdev(gpu_sharing, selected_backend)
            if sys.platform == "darwin":
                accel_name = "hvf" if platform.machine().lower() == "x86_64" else "tcg"
                accel = ["-accel", accel_name]
            else:
                accel_name = "kvm" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg"
                accel = ["-accel", accel_name]
            command = [qemu, "-name", "highnet-linux", *accel, "-m", str(ram), "-smp", str(cpu), "-display", "none", "-monitor", f"unix:{monitor},server,nowait", "-drive", f"file={image},if=virtio", "-netdev", netdev, "-device", f"e1000,netdev=net0,mac={VM_MAC}"]
            lock_path = data_dir() / "qemu-launch.lock"
            lock_file = lock_path.open("a+")
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock_file.close()
                raise RuntimeError("Another HighNet launcher is already managing the VM") from None
            existing_pid = self._pid_from_file()
            if existing_pid is not None and self._pid_alive(existing_pid):
                lock_file.close()
                raise RuntimeError(f"QEMU is already running (PID {existing_pid})")
            self._append(f"Starting QEMU with {accel_name.upper()} acceleration" if accel_name != "tcg" else "Starting QEMU with software emulation")
            proc, accel_name, accel_fallback = _spawn_qemu_with_accel_fallback(command, accel_name)
            if accel_fallback:
                self._append("HVF is unavailable; QEMU continued with TCG software emulation.")
            with self.lock:
                self.process = proc
                self.launch_done = True
                self._pid_file().write_text(str(proc.pid), encoding="ascii")
                os.chmod(self._pid_file(), 0o600)
            threading.Thread(target=self._read_stderr, args=(proc,), daemon=True).start()
            unlock_delay = max(0, int(os.environ.get("HIGHNET_LUKS_UNLOCK_DELAY", "40"))) + 5
            self._append(f"QEMU started (PID {proc.pid}); waiting {unlock_delay} seconds for LUKS prompt…")
            time.sleep(unlock_delay)
            if proc.poll() is None:
                self._send_password(monitor, password)
                self._append("LUKS unlock input sent; waiting for guest API on port 3004…")
            for index in range(len(password)):
                password[index] = 0
            restart_attempts = 0
            next_restart_at = 0.0
            restart_limit_logged = False
            while proc.poll() is None:
                with self.lock:
                    should_restart_gpu = gpu_sharing and not self.stop_requested
                    gpu_proc = self.rpc_process
                    active_backend = "lupine" if self.gpu_backend and self.gpu_backend.startswith("LUPINE") else "llama"
                if should_restart_gpu and (gpu_proc is None or gpu_proc.poll() is not None):
                    now = time.monotonic()
                    if restart_attempts < 3 and now >= next_restart_at:
                        restart_attempts += 1
                        self._append(f"GPU RPC exited while VM is running; restart attempt {restart_attempts}/3 ({active_backend}).")
                        try:
                            replacement, backend_name, devices = rpc.start(
                                data_dir() / "llama-rpc.log", backend=active_backend,
                            )
                            with self.lock:
                                if self.stop_requested:
                                    rpc.stop(replacement)
                                else:
                                    self.rpc_process = replacement
                                    self.gpu_backend = backend_name
                                    self.gpu_devices = devices
                                    self.gpu_port = rpc.port_for_backend(backend_name)
                            if self.stop_requested:
                                break
                            self._append(f"GPU RPC recovered: {backend_name} at {rpc.GUEST_RPC_HOST}:{self.gpu_port}.")
                        except Exception as exc:
                            with self.lock:
                                self.rpc_process = None
                            self._append(f"GPU RPC restart attempt {restart_attempts} failed: {exc}")
                        next_restart_at = time.monotonic() + 2
                    elif restart_attempts >= 3 and not restart_limit_logged:
                        restart_limit_logged = True
                        self._append("GPU RPC restart limit reached; VM continues without host GPU sharing.")
                time.sleep(0.25)
            proc.wait()
            rpc.stop(self.rpc_process)
            self.rpc_process = None
            self.gpu_backend = None
            self.gpu_port = None
            self.gpu_devices = []
            self._append(f"QEMU exited with status {proc.returncode}")
            with self.lock:
                if self.process is proc:
                    self.process = None
                self._pid_file().unlink(missing_ok=True)
            lock_file.close()
        except Exception as exc:
            self._append(f"Launch failed: {exc}")
            with self.lock:
                proc = self.process
                self.process = None
                self.launch_done = True
                self._pid_file().unlink(missing_ok=True)
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            rpc.stop(self.rpc_process)
            self.rpc_process = None
            self.gpu_backend = None
            self.gpu_port = None
            self.gpu_devices = []
            if password is not None:
                for index in range(len(password)):
                    password[index] = 0
            if lock_file is not None:
                lock_file.close()

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        if proc.stderr is None:
            return
        try:
            for line in iter(proc.stderr.readline, b""):
                text = line.decode("utf-8", "replace").strip()
                if text:
                    self._append(text)
        except (OSError, ValueError):
            pass

    def stop(self) -> None:
        with self.lock:
            self.stop_requested = True
        rpc.stop(self.rpc_process)
        self.rpc_process = None
        self.gpu_backend = None
        self.gpu_port = None
        self.gpu_devices = []
        with self.lock:
            proc = self.process
            if proc is None:
                pid = self._pid_from_file()
                if pid is not None and self._pid_alive(pid):
                    try:
                        os.kill(pid, signal.SIGTERM)
                    except OSError:
                        pass
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and self._pid_alive(pid):
                        time.sleep(.2)
                    if self._pid_alive(pid):
                        os.kill(pid, signal.SIGKILL)
                self._pid_file().unlink(missing_ok=True)
                return
            if proc.poll() is not None:
                self.process = None
                self._pid_file().unlink(missing_ok=True)
                return
            proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        with self.lock:
            if self.process is proc:
                self.process = None
            self._pid_file().unlink(missing_ok=True)
            self.log.append("VM stopped")


manager = VmManager()
