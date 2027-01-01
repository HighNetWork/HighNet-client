# -*- coding: utf-8 -*-
"""HighNetwork VM launcher for Windows."""

import os
import sys
import subprocess
import socket
import random
import secrets
import hashlib
import tempfile
import urllib.request
import pathlib
import ctypes
import time
import json
import shutil
import threading
import http.client
import urllib.error
from urllib.parse import urlsplit
from llama_rpc import VM_RPC_CLIENT_PORT
from device_identity import (
    decrypt_luks_password,
    load_or_issue_certificate,
    sign_device_request,
)


def _client_config():
    program_data = os.environ.get("PROGRAMDATA")
    if program_data:
        config_path = os.path.join(program_data, "HighNet", "client.json")
        try:
            with open(config_path, "r", encoding="utf-8") as config_file:
                config = json.load(config_file)
            if isinstance(config, dict):
                return config
        except (OSError, ValueError, AttributeError):
            pass
    return {}


_CLIENT_CONFIG = _client_config()

DEFAULT_NODE_API_URL = "https://node-api.highnet.work"
LEGACY_LOOPBACK_API_URL = "http://127.0.0.1:8081"


def _configured_node_api_url():
    environment_override = os.environ.get("HIGHNET_NODE_API_URL", "").strip()
    if environment_override:
        return environment_override.rstrip("/")
    configured = _CLIENT_CONFIG.get("api_url", "")
    if isinstance(configured, str) and configured.strip():
        configured = configured.strip().rstrip("/")
        # Older installers wrote the development loopback endpoint as the
        # default. Treat only that exact legacy value as a default so upgrades
        # move to production while explicit environment overrides still work.
        if configured != LEGACY_LOOPBACK_API_URL:
            return configured
    return DEFAULT_NODE_API_URL


# ================= НАСТРОЙКИ =================

DEFAULT_RAM_MB = 2048
DEFAULT_CPU_CORES = 2
QEMU_ARGS = ["-m", str(DEFAULT_RAM_MB), "-smp", str(DEFAULT_CPU_CORES)]
QEMU_ACCEL_MODE = os.environ.get("HIGHNET_QEMU_ACCEL", "auto").strip().lower()  # auto|whpx|none
VM_MAC = "52:54:00:12:34:56"
VM_NET_MODEL = os.environ.get("HIGHNET_VM_NET_MODEL", "e1000").strip().lower()  # e1000|virtio|rtl8139
if VM_NET_MODEL == "virtio":
    VM_NET_DEVICE = f"virtio-net,netdev=net0,mac={VM_MAC},mq=off,vectors=2"
elif VM_NET_MODEL == "rtl8139":
    VM_NET_DEVICE = f"rtl8139,netdev=net0,mac={VM_MAC}"
else:
    VM_NET_DEVICE = f"e1000,netdev=net0,mac={VM_MAC}"
QCOW2_FILENAME = "compute.qcow2"
NODE_API_URL = _configured_node_api_url()
_DEVICE_CREDENTIALS = None
_DEVICE_CREDENTIALS_LOCK = threading.Lock()
NO_GUI = os.environ.get("HIGHNET_NO_GUI", "0").strip() == "1"
VM_LAUNCH_MUTEX_NAME = "Global\\HighNetVmLaunchLock-v1"

# NAT fallback
_NAT_HOST_BIND_REQUESTED = os.environ.get("HIGHNET_NAT_BIND", "127.0.0.1").strip()
NAT_HOST_BIND = (
    _NAT_HOST_BIND_REQUESTED
    if _NAT_HOST_BIND_REQUESTED in {"127.0.0.1", "0.0.0.0"}
    else "127.0.0.1"
)
NAT_FORWARDS = [
    ("tcp", 22222, 22, "SSH"),
    ("tcp", 8388, 8388, "Shadowsocks tcp"),
    ("udp", 8388, 8388, "Shadowsocks udp"),
    ("tcp", 2377, 2377, "Swarm manager"),
    ("tcp", 7946, 7946, "Swarm gossip tcp"),
    ("udp", 7946, 7946, "Swarm gossip udp"),
    ("udp", 4789, 4789, "Swarm overlay"),
    ("tcp", 3004, 3004, "HighNet device status"),
]
SSH_DEFAULT_HOST_PORT = 22222

# Пароль для разблокировки LUKS (вводится автоматически при запросе в консоли VM)
LUKS_UNLOCK_DELAY = int(os.environ.get("HIGHNET_LUKS_UNLOCK_DELAY", "40"))

PS_UTF8 = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "

# =============================================
# Утилиты
# =============================================

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


class VmLaunchLock:
    """Cross-process lock shared by the GUI launcher and logon task."""

    def __init__(self, timeout=240):
        self.timeout = timeout
        self.handle = None
        self.acquired = False

    def acquire(self):
        if os.name != "nt":
            raise OSError("The VM launch mutex is only implemented for Windows.")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        kernel.CreateMutexW.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        kernel.WaitForSingleObject.restype = ctypes.c_uint32
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel.CloseHandle.restype = ctypes.c_int
        self.handle = kernel.CreateMutexW(None, False, VM_LAUNCH_MUTEX_NAME)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        result = kernel.WaitForSingleObject(self.handle, int(self.timeout * 1000))
        if result in (0x00000000, 0x00000080):  # WAIT_OBJECT_0 / WAIT_ABANDONED
            self.acquired = True
            return self
        kernel.CloseHandle(self.handle)
        self.handle = None
        if result == 0x00000102:  # WAIT_TIMEOUT
            raise TimeoutError("Another HighNet launcher is still preparing the VM.")
        raise ctypes.WinError(ctypes.get_last_error())

    def release(self):
        if self.handle is None:
            return
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if self.acquired:
            kernel.ReleaseMutex.argtypes = (ctypes.c_void_p,)
            kernel.ReleaseMutex.restype = ctypes.c_int
            kernel.ReleaseMutex(self.handle)
            self.acquired = False
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel.CloseHandle.restype = ctypes.c_int
        kernel.CloseHandle(self.handle)
        self.handle = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, exc_type, exc_value, traceback):
        self.release()
        return False


def vm_launch_lock(timeout=240):
    return VmLaunchLock(timeout)

def get_runtime_dir():
    if getattr(sys, "frozen", False):
        configured = os.environ.get("HIGHNET_DATA_DIR", "").strip()
        if not configured:
            configured = _CLIENT_CONFIG.get("data_dir", "")
        if isinstance(configured, str) and configured.strip():
            return os.path.abspath(os.path.expandvars(configured.strip()))
        if os.name == "nt":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                return os.path.join(local_app_data, "HighNet", "data")
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def get_bundle_dir():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))

def get_gui_static_dir():
    return os.path.join(get_bundle_dir(), "frontend", "dist")

# =============================================
# Язык интерфейса для splash-экранов
# =============================================

_UI_LANGUAGES = ("ru", "en", "de", "es", "fr", "zh")

_SPLASH_TEXT = {
    "ru": {
        "server": "Запуск локального сервера...",
        "opening": "Открытие интерфейса...",
        "server_error": "Ошибка запуска: {0}",
        "open_error": "Ошибка открытия интерфейса: {0}",
    },
    "en": {
        "server": "Starting local server...",
        "opening": "Opening the interface...",
        "server_error": "Startup error: {0}",
        "open_error": "Could not open the interface: {0}",
    },
    "de": {
        "server": "Lokalen Server starten...",
        "opening": "Oberfläche wird geöffnet...",
        "server_error": "Startfehler: {0}",
        "open_error": "Oberfläche konnte nicht geöffnet werden: {0}",
    },
    "es": {
        "server": "Iniciando el servidor local...",
        "opening": "Abriendo la interfaz...",
        "server_error": "Error de inicio: {0}",
        "open_error": "No se pudo abrir la interfaz: {0}",
    },
    "fr": {
        "server": "Démarrage du serveur local...",
        "opening": "Ouverture de l'interface...",
        "server_error": "Erreur de démarrage : {0}",
        "open_error": "Impossible d'ouvrir l'interface : {0}",
    },
    "zh": {
        "server": "正在启动本地服务器...",
        "opening": "正在打开界面...",
        "server_error": "启动错误：{0}",
        "open_error": "无法打开界面：{0}",
    },
}


def _normalize_ui_language(value):
    if not isinstance(value, str):
        return None
    code = value.strip().lower().replace("_", "-").split("-")[0]
    return code if code in _UI_LANGUAGES else None


def _resolve_ui_language(saved, preferred):
    """UI language: saved choice first, then system preference, then English."""
    if isinstance(saved, str) and saved.strip().lower() != "auto":
        code = _normalize_ui_language(saved)
        if code:
            return code
    for item in preferred or ():
        code = _normalize_ui_language(item)
        if code:
            return code
    return "en"


def _preferred_ui_languages():
    """Windows preferred UI languages in order (same list browsers report)."""
    if os.name != "nt":
        return []
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Control Panel\International\User Profile"
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Languages")
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value]
        if isinstance(value, str):
            return [item for item in value.split("\x00") if item]
    except (OSError, ValueError):
        pass
    try:
        import locale

        return [locale.getdefaultlocale()[0] or ""]
    except Exception:
        return []


def _ui_preferences_path():
    return os.path.join(get_runtime_dir(), ".highnet_ui_preferences.json")


def _saved_ui_language():
    try:
        with open(_ui_preferences_path(), "r", encoding="utf-8") as preferences:
            value = json.load(preferences).get("language")
        return value if isinstance(value, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def _ui_language():
    return _resolve_ui_language(_saved_ui_language(), _preferred_ui_languages())


def _path_for_qemu(path):
    """
    На Windows QEMU падает (код 1) при путях с кириллицей/не-ASCII в командной строке.
    Возвращаем короткий путь (8.3) для QEMU; иначе исходный путь.
    """
    if not path or os.name != "nt":
        return path
    try:
        path = os.path.abspath(path)
        kernel32 = ctypes.windll.kernel32
        buf_size = 0
        while True:
            buf = ctypes.create_unicode_buffer(buf_size)
            needed = kernel32.GetShortPathNameW(path, buf, buf_size)
            if buf_size >= needed and needed > 0:
                return buf.value or path
            if needed == 0:
                break
            buf_size = needed
    except Exception:
        pass
    if path and any(ord(c) > 127 for c in path):
        print("[!] Путь с кириллицей; короткий путь (8.3) недоступен. Перенесите папку VM в путь только с латиницей.")
    return path

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def run(cmd, capture=False):
    print(f"> {cmd}")
    if capture:
        return subprocess.run(
            cmd,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=_CREATE_NO_WINDOW,
        )
    return subprocess.run(cmd, shell=True, creationflags=_CREATE_NO_WINDOW)

def ps_run(ps_cmd, capture=True):
    full_cmd = f'powershell -Command "{PS_UTF8}{ps_cmd}"'
    return run(full_cmd, capture=capture)

def ps_json(ps_cmd):
    result = ps_run(f"{ps_cmd} | ConvertTo-Json")
    stdout = result.stdout.decode('utf-8', errors='replace').strip()
    if not stdout:
        return []
    try:
        data = json.loads(stdout)
        if isinstance(data, dict):
            data = [data]
        return data
    except json.JSONDecodeError as e:
        print(f"[!] JSON parse error: {e}\n[debug] raw: {stdout[:500]}")
        return []

# =============================================
# GUI выбора ресурсов (RAM/CPU/Disk grow)
# =============================================

class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("sullAvailExtendedVirtual", ctypes.c_uint64),
    ]

def get_host_memory_mb():
    """(total_mb, avail_mb) физическая память."""
    st = _MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    if not ok:
        return 0, 0
    return int(st.ullTotalPhys // (1024 * 1024)), int(st.ullAvailPhys // (1024 * 1024))

def clamp_int(x, lo, hi):
    try:
        x = int(x)
    except Exception:
        x = lo
    return max(lo, min(hi, x))

def _profile_path(runtime_dir):
    return os.path.join(runtime_dir, ".highnet_vm_profile.json")

def load_last_profile(runtime_dir):
    try:
        with open(_profile_path(runtime_dir), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_last_profile(runtime_dir, profile):
    try:
        with open(_profile_path(runtime_dir), "w", encoding="utf-8") as f:
            json.dump(profile, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def get_qemu_img_path(bundle_dir):
    return os.path.join(bundle_dir, "qemu", "qemu-img.exe")

def get_qcow2_virtual_size_gb(bundle_dir, qcow2_path):
    """Возвращает virtual size qcow2 в GB (ceil). None если qemu-img недоступен."""
    qemu_img = get_qemu_img_path(bundle_dir)
    if not os.path.isfile(qemu_img):
        return None
    r = subprocess.run(
        [qemu_img, "info", "--output=json", qcow2_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=os.path.dirname(qemu_img),
        creationflags=_CREATE_NO_WINDOW,
    )
    if r.returncode != 0:
        return None
    try:
        data = json.loads(r.stdout.decode("utf-8", errors="replace"))
        vs = data.get("virtual-size")
        if isinstance(vs, int) and vs > 0:
            gb = int((vs + (1024**3 - 1)) // (1024**3))
            return max(1, gb)
    except Exception:
        return None
    return None

def get_qcow2_actual_size_gb(bundle_dir, qcow2_path):
    """Return qcow2's currently allocated host storage, rounded up to GB."""
    qemu_img = get_qemu_img_path(bundle_dir)
    if not os.path.isfile(qemu_img):
        return None
    r = subprocess.run(
        [qemu_img, "info", "--output=json", qcow2_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=os.path.dirname(qemu_img),
        creationflags=_CREATE_NO_WINDOW,
    )
    if r.returncode != 0:
        return None
    try:
        data = json.loads(r.stdout.decode("utf-8", errors="replace"))
        actual = data.get("actual-size")
        if isinstance(actual, int) and actual >= 0:
            return int((actual + (1024**3 - 1)) // (1024**3))
    except Exception:
        return None
    return None

def resize_qcow2_if_needed(bundle_dir, qcow2_path, target_gb):
    """Увеличивает qcow2 virtual size до target_gb (только рост)."""
    if not target_gb:
        return
    qemu_img = get_qemu_img_path(bundle_dir)
    if not os.path.isfile(qemu_img):
        raise RuntimeError("qemu-img.exe не найден")
    cur_gb = get_qcow2_virtual_size_gb(bundle_dir, qcow2_path)
    if cur_gb is None:
        raise RuntimeError("не удалось определить размер qcow2 (qemu-img info)")
    if int(target_gb) <= int(cur_gb):
        return
    print(f"[i] Увеличиваем диск qcow2: {cur_gb}GB -> {int(target_gb)}GB ...")
    r = subprocess.run(
        [qemu_img, "resize", qcow2_path, f"{int(target_gb)}G"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=os.path.dirname(qemu_img),
        creationflags=_CREATE_NO_WINDOW,
    )
    if r.returncode != 0:
        out = r.stdout.decode("utf-8", errors="replace").strip()
        err = r.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"qemu-img resize failed: {out} {err}".strip())
    print("[i] Диск увеличен.")

# =============================================
# Обнаружение запущенного QEMU
# =============================================

class ExistingProcess:
    """Обёртка над уже запущенным процессом, имитирует subprocess.Popen."""
    STILL_ACTIVE = 259

    def __init__(self, pid):
        self.pid = pid
        self._returncode = None

    def poll(self):
        if self._returncode is not None:
            return self._returncode
        PROCESS_QUERY_LIMITED = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED, False, self.pid)
        if not h:
            self._returncode = -1
            return self._returncode
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        if code.value == self.STILL_ACTIVE:
            return None
        self._returncode = code.value
        return self._returncode

    def terminate(self):
        PROCESS_TERMINATE = 0x0001
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_TERMINATE, False, self.pid)
        if h:
            ctypes.windll.kernel32.TerminateProcess(h, 1)
            ctypes.windll.kernel32.CloseHandle(h)

    def kill(self):
        self.terminate()

    def wait(self):
        SYNCHRONIZE = 0x00100000
        h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, self.pid)
        if h:
            ctypes.windll.kernel32.WaitForSingleObject(h, 0xFFFFFFFF)
            ctypes.windll.kernel32.CloseHandle(h)


def find_running_qemu():
    """
    Ищет процесс qemu-system-x86_64.exe.
    Возвращает (ExistingProcess, mode_text) или (None, None).
    mode_text определяется из командной строки процесса.
    """
    NO_WINDOW = 0x08000000
    try:
        r = subprocess.run(
            ["tasklist", "/fi", "imagename eq qemu-system-x86_64.exe", "/fo", "csv", "/nh"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=NO_WINDOW,
        )
        lines = r.stdout.decode("utf-8", errors="replace").strip().splitlines()
        for line in lines:
            parts = [x.strip('"') for x in line.split(",")]
            if parts and parts[0].lower() == "qemu-system-x86_64.exe" and len(parts) >= 2:
                try:
                    pid = int(parts[1])
                except ValueError:
                    continue
                mode_text = _detect_qemu_mode(pid)
                return ExistingProcess(pid), mode_text
    except Exception as e:
        print(f"[!] find_running_qemu: {e}")
    return None, None


def _process_image_path(pid):
    """Return a process image path through Windows CIM without opening a console."""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').ExecutablePath"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000,
            timeout=8,
        )
        if result.returncode == 0:
            return result.stdout.decode("utf-8", errors="replace").strip()
    except Exception:
        pass
    return ""


def _qemu_runtime_owner(pid):
    """Classify a running QEMU by its bundled HighNet runtime directory."""
    image = _process_image_path(pid).replace("/", "\\").lower()
    if "\\runtime-tui" in image:
        return "tui"
    if "\\highnet\\runtime\\" in image:
        return "gui"
    return "unknown"


def _api_listener_is_tui_owned(port):
    """Avoid reusing a GUI API even if it happens to report the same QEMU PID."""
    try:
        command = (
            f"$c=Get-NetTCPConnection -State Listen -LocalPort {int(port)} "
            "-ErrorAction SilentlyContinue | Select-Object -First 1; "
            "if($c){(Get-CimInstance Win32_Process -Filter ('ProcessId=' + $c.OwningProcess)).ExecutablePath}"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000,
            timeout=8,
        )
        image = result.stdout.decode("utf-8", errors="replace").strip().replace("/", "\\").lower()
        return result.returncode == 0 and "\\runtime-tui" in image
    except Exception:
        return False


def _api_reports_running_pid(api_url, expected_pid):
    """Verify an existing same-TUI API controls the exact QEMU process."""
    try:
        with urllib.request.urlopen(f"{api_url}/api/session", timeout=2) as response:
            token = (json.loads(response.read().decode("utf-8")) or {}).get("token")
        if not token:
            return False
        request = urllib.request.Request(
            f"{api_url}/api/status",
            headers={"X-HighNet-GUI-Token": token},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            status = json.loads(response.read().decode("utf-8")) or {}
        return status.get("running") is True and int(status.get("pid", -1)) == int(expected_pid)
    except Exception:
        return False


def _detect_qemu_mode(pid):
    """Определяет сетевой режим по командной строке QEMU-процесса."""
    try:
        r = subprocess.run(
            ["powershell", "-Command",
             f"(Get-WmiObject Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=0x08000000,
        )
        cmdline = r.stdout.decode("utf-8", errors="replace").lower()
        if "netdev user" in cmdline or "-netdev user" in cmdline:
            return "user-mode NAT"
    except Exception:
        pass
    return "unknown"


def run_webview_gui():
    """
    Запуск веб-интерфейса в pywebview (Material 3).
    Сервер API + статика из frontend/dist; окно открывает локальный URL.
    Старый tkinter GUI отключён — используется этот интерфейс.
    """
    # In PyInstaller's onedir layout, bundled data files (including the
    # frontend) live under sys._MEIPASS, not beside the extracted executable.
    static_dir = get_gui_static_dir()
    configured_gui_port = os.environ.get(
        "HIGHNET_GUI_PORT", str(_CLIENT_CONFIG.get("gui_port", 8765))
    )
    try:
        gui_port = int(configured_gui_port)
    except (TypeError, ValueError):
        gui_port = 8765
    if not os.path.isdir(static_dir):
        print("[!] Фронтенд не собран: cd frontend && npm run build")
        print(f"[i] Запустите только API и откройте после сборки в браузере: http://127.0.0.1:{gui_port}")

    language = _ui_language()
    splash_text = _SPLASH_TEXT.get(language, _SPLASH_TEXT["en"])

    # Splash повторяет стартовый экран фронтенда (Dashboard, screen === 'boot'):
    # фирменный фон на весь экран + спиннер и подпись у нижнего края.
    # Картинка подставляется как file:// URI, поэтому splash рендерится из
    # временного файла: WebView2 NavigateToString ограничен 2 МБ.
    splash_bg_path = os.path.join(static_dir, "highnet-loading-bg.png")
    splash_bg_tag = ""
    if os.path.isfile(splash_bg_path):
        try:
            splash_bg_tag = (
                '<img class="boot__bg" src="{0}" alt="" aria-hidden="true" />'
                .format(pathlib.Path(splash_bg_path).resolve().as_uri())
            )
        except (OSError, ValueError):
            splash_bg_tag = ""

    splash_html = """<!doctype html>
<html lang="__LANG__">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <style>
    :root { color-scheme: dark; }
    html, body { height: 100%; margin: 0; }
    body {
      background: #17151c;
      color: #f6f3fb;
      font-family: 'Manrope', 'Helvetica', 'Arial', sans-serif;
      user-select: none;
      overflow: hidden;
    }
    .boot {
      position: relative;
      min-height: 100vh;
      display: flex;
      align-items: flex-end;
      justify-content: center;
      overflow: hidden;
      padding: 0 24px 48px;
      box-sizing: border-box;
    }
    .boot__bg {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      object-fit: cover;
      object-position: center;
    }
    .boot__status {
      position: relative;
      z-index: 10;
      display: flex;
      align-items: center;
      gap: 12px;
      color: #fff;
      text-shadow: 0 2px 12px rgba(0, 0, 0, 0.9);
    }
    .boot__spinner {
      width: 20px;
      height: 20px;
      flex-shrink: 0;
      border-radius: 9999px;
      border: 2px solid rgba(255, 255, 255, 0.4);
      border-top-color: #fff;
      animation: boot-spin 1s linear infinite;
    }
    @keyframes boot-spin { to { transform: rotate(360deg); } }
    .boot__title { display: block; font-size: 14px; font-weight: 600; }
    .boot__line { display: block; margin-top: 2px; font-size: 12px; line-height: 16px; }
  </style>
</head>
<body>
  <main class="boot">
    __SPLASH_BG__
    <div class="boot__status">
      <span class="boot__spinner" aria-hidden="true"></span>
      <span>
        <span class="boot__title">HighNet</span>
        <span class="boot__line" id="status">__INITIAL_STATUS__</span>
      </span>
    </div>
  </main>
  <script>
    window.__setStatus = function(text) {
      var el = document.getElementById('status');
      if (el) el.textContent = text || '';
    };
  </script>
</body>
</html>""".replace("__SPLASH_BG__", splash_bg_tag).replace(
        "__LANG__", language
    ).replace("__INITIAL_STATUS__", splash_text["server"])

    def _set_splash_status(window, text):
        try:
            safe = json.dumps(text)
            window.evaluate_js(f"window.__setStatus && window.__setStatus({safe})")
        except Exception:
            pass

    try:
        import webview
    except ImportError:
        try:
            from gui_server import run_server
            url, _ = run_server(host="127.0.0.1", port=gui_port, static_dir=static_dir)
        except ImportError as e:
            print(f"[!] Ошибка: {e}")
            print("[i] Установите: pip install flask pywebview")
            sys.exit(1)
        print("[!] Установите pywebview: pip install pywebview")
        print(f"[i] Откройте в браузере: {url}")
        input("Нажмите Enter для выхода...")
        return

    splash_path = os.path.join(tempfile.gettempdir(), "highnet-splash.html")
    splash_url = None
    try:
        with open(splash_path, "w", encoding="utf-8") as splash_file:
            splash_file.write(splash_html)
        splash_url = pathlib.Path(splash_path).resolve().as_uri()
    except (OSError, ValueError):
        splash_url = None

    if splash_url:
        window = webview.create_window(
            "HighNet",
            url=splash_url,
            width=480,
            height=800,
            min_size=(480, 800),
            resizable=False,
            background_color="#17151c",
        )
    else:
        window = webview.create_window(
            "HighNet",
            html=splash_html,
            width=480,
            height=800,
            min_size=(480, 800),
            resizable=False,
            background_color="#17151c",
        )

    def _boot(window):
        _set_splash_status(window, splash_text["server"])
        try:
            from gui_server import run_server
            url, _ = run_server(host="127.0.0.1", port=gui_port, static_dir=static_dir)
        except Exception as e:
            _set_splash_status(window, splash_text["server_error"].format(e))
            print(f"[!] Ошибка запуска GUI: {e}")
            return
        _set_splash_status(window, splash_text["opening"])
        try:
            window.load_url(url)
        except Exception as e:
            _set_splash_status(window, splash_text["open_error"].format(e))
            print(f"[!] Ошибка открытия интерфейса: {e}")
            return
        try:
            os.remove(splash_path)
        except OSError:
            pass

    webview.start(_boot, window)


def run_opentui_tui():
    """Keep Python/Flask diagnostics out of OpenTUI's alternate-screen renderer."""
    console_stdin, console_stdout, console_stderr = sys.stdin, sys.stdout, sys.stderr
    with open(os.devnull, "w", encoding="utf-8", buffering=1) as sink:
        sys.stdout = sink
        sys.stderr = sink
        try:
            return _run_opentui_tui_backend(console_stdin, console_stdout, console_stderr)
        finally:
            sys.stdout = console_stdout
            sys.stderr = console_stderr


def _run_opentui_tui_backend(console_stdin, console_stdout, console_stderr):
    """Start the local API without a GUI, then launch the bundled OpenTUI UI."""
    bundle_dir = get_bundle_dir()
    tui_exe = os.path.join(bundle_dir, "tui", "highnet-tui-runtime.exe")
    startup_error = None
    api_url = None
    existing_qemu = None
    same_tui_session = False
    if not os.path.isfile(tui_exe):
        startup_error = f"OpenTUI runtime is missing from the package: {tui_exe}"
    elif not os.path.isfile(os.path.join(bundle_dir, "qemu", "qemu-system-x86_64.exe")):
        startup_error = "The bundled QEMU x86_64 runtime is missing from the TUI package."
    else:
        existing_qemu, _mode = find_running_qemu()
        if existing_qemu is not None and existing_qemu.poll() is None:
            owner = _qemu_runtime_owner(existing_qemu.pid)
            if owner == "tui":
                # Recover the status UI for a TUI-owned VM after its previous
                # console/API host disappeared. This reuses the QEMU and RPC
                # supervisor; it never creates another VM or GPU service.
                same_tui_session = True
            else:
                startup_error = f"VM already running in another HighNet session (PID={existing_qemu.pid}); TUI will not attach or start a duplicate."

    if startup_error is None:
        configured_port = os.environ.get("HIGHNET_GUI_PORT", str(_CLIENT_CONFIG.get("gui_port", 8765)))
        try:
            gui_port = int(configured_port)
        except (TypeError, ValueError):
            gui_port = 8765
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                port_occupied = listener.connect_ex(("127.0.0.1", gui_port)) == 0
            if port_occupied:
                candidate_url = f"http://127.0.0.1:{gui_port}"
                if not (
                    same_tui_session
                    and existing_qemu is not None
                    and _api_listener_is_tui_owned(gui_port)
                    and _api_reports_running_pid(candidate_url, existing_qemu.pid)
                ):
                    raise RuntimeError(f"HighNet API port {gui_port} is already occupied; close the other HighNet UI first.")
                api_url = candidate_url
            else:
                from gui_server import run_server
                static_dir = get_gui_static_dir()
                api_url, _api_thread = run_server(
                    host="127.0.0.1", port=gui_port, static_dir=static_dir,
                    allow_existing_qemu_attach=same_tui_session,
                )
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(f"{api_url}/api/session", timeout=0.5) as response:
                        if response.status == 200:
                            break
                except Exception:
                    time.sleep(0.1)
            else:
                startup_error = f"HighNet API did not become ready at {api_url}."
                api_url = None
        except Exception as exc:
            startup_error = str(exc)
            api_url = None

    environment = os.environ.copy()
    if api_url:
        environment["HIGHNET_API_URL"] = api_url
    if startup_error:
        environment["HIGHNET_TUI_STARTUP_ERROR"] = startup_error
    else:
        environment.pop("HIGHNET_TUI_STARTUP_ERROR", None)

    try:
        process = subprocess.Popen(
            [tui_exe],
            cwd=os.path.dirname(tui_exe),
            env=environment,
            stdin=console_stdin,
            stdout=console_stdout,
            stderr=console_stderr,
            close_fds=True,
        )
    except OSError as exc:
        print(f"[!] OpenTUI could not start: {exc}", file=console_stderr)
        return 1
    return process.wait()

# =============================================
# QCOW2
# =============================================

def _node_api_request(path, method="GET", body=None, timeout=30):
    if not NODE_API_URL:
        raise RuntimeError("Не задан адрес службы сети HighNet")
    parsed_api_url = urlsplit(NODE_API_URL)
    if parsed_api_url.scheme != "https" and not (
        parsed_api_url.scheme == "http" and parsed_api_url.hostname in ("127.0.0.1", "localhost", "::1")
    ):
        raise RuntimeError("HighNet network service must use HTTPS (HTTP is allowed only on loopback)")
    url = f"{NODE_API_URL}{path}"
    data = json.dumps(body, separators=(",", ":")).encode("utf-8") if body is not None else b""
    global _DEVICE_CREDENTIALS
    with _DEVICE_CREDENTIALS_LOCK:
        if _DEVICE_CREDENTIALS is None:
            expected_ca_sha256 = os.environ.get(
                "HIGHNET_DEVICE_CA_SHA256", ""
            ).strip() or _CLIENT_CONFIG.get("device_ca_sha256", "")
            _DEVICE_CREDENTIALS = load_or_issue_certificate(
                NODE_API_URL,
                expected_ca_sha256=expected_ca_sha256,
            )
        credentials = _DEVICE_CREDENTIALS
    timestamp = int(time.time())
    nonce = secrets.token_urlsafe(24)
    headers = sign_device_request(
        credentials, method, path, timestamp, nonce, data
    )
    headers["Cache-Control"] = "no-store"
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=data if body is not None else None, headers=headers, method=method
    )
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except Exception as exc:
        # Do not log request headers, node tokens, or response bodies.
        raise RuntimeError(f"HighNet network service request failed ({type(exc).__name__})") from None


def fetch_luks_password():
    """Fetch the device-encrypted unlock response into a mutable buffer."""
    with _node_api_request("/v1/unlock", method="POST", body={}, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    encrypted_password = payload.get("encrypted_luks_password")
    if not isinstance(encrypted_password, str) or not encrypted_password:
        raise RuntimeError("HighNet network service returned no device-encrypted unlock credential")
    return decrypt_luks_password(_DEVICE_CREDENTIALS, encrypted_password)


def fetch_luks_password_waiting_for_api(timeout=180, retry_interval=5):
    """Wait for a temporarily unavailable HighNet network service before starting QEMU."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return fetch_luks_password()
        except Exception as exc:
            message = str(exc)
            transient = (
                "Could not reach the HighNet network service" in message
                or "HighNet network service request failed (URLError)" in message
            )
            if not transient or time.monotonic() >= deadline:
                if transient:
                    raise RuntimeError(
                        f"HighNet network service was unavailable for {timeout} seconds: {message}"
                    ) from None
                raise
            print("[i] Waiting for the HighNet network service before starting QEMU...")
            time.sleep(min(retry_interval, max(0, deadline - time.monotonic())))


def ensure_qcow2(runtime_dir):
    os.makedirs(runtime_dir, exist_ok=True)
    path = os.path.join(runtime_dir, QCOW2_FILENAME)
    if os.path.isfile(path):
        print(f"[i] Образ найден: {path}")
        return path
    print(f"[i] Получаем разрешение и скачиваем {QCOW2_FILENAME}...")
    temp_path = None
    try:
        with _node_api_request("/v1/manifest", timeout=60) as response:
            manifest = json.loads(response.read().decode("utf-8"))
        expected_size = int(manifest["size"])
        expected_hash = str(manifest["sha256"]).lower()
        if expected_size <= 0 or len(expected_hash) != 64:
            raise RuntimeError("Некорректный манифест образа")
        try:
            bytes.fromhex(expected_hash)
        except ValueError:
            raise RuntimeError("Некорректная SHA-256 в манифесте образа") from None
        reserve_bytes = max(128 * 1024 * 1024, expected_size // 20)
        required_bytes = expected_size + reserve_bytes
        free_bytes = shutil.disk_usage(runtime_dir).free
        if free_bytes < required_bytes:
            raise RuntimeError(
                "Недостаточно места для загрузки образа: "
                f"нужно около {required_bytes / (1024 ** 3):.1f} GiB, "
                f"свободно {free_bytes / (1024 ** 3):.1f} GiB"
            )
        image_url = manifest.get("image")
        parsed_image_url = urlsplit(image_url) if isinstance(image_url, str) else None
        if (
            parsed_image_url is None
            or not parsed_image_url.path.startswith("/")
            or parsed_image_url.netloc
            or parsed_image_url.scheme
        ):
            raise RuntimeError("Некорректный URL образа в манифесте")

        fd, temp_path = tempfile.mkstemp(prefix=".compute-", suffix=".download", dir=runtime_dir)
        os.close(fd)
        image_path = parsed_image_url.path
        credentials = _DEVICE_CREDENTIALS
        for attempt in range(3):
            image_headers = sign_device_request(
                credentials,
                "GET",
                image_path,
                int(time.time()),
                secrets.token_urlsafe(24),
                b"",
            )
            image_headers["Cache-Control"] = "no-store"
            image_request = urllib.request.Request(
                urllib.parse.urljoin(f"{NODE_API_URL}/", image_path.lstrip("/")),
                headers=image_headers,
            )
            digest = hashlib.sha256()
            received = 0
            last_progress = 0
            try:
                with open(temp_path, "wb") as target, urllib.request.urlopen(
                    image_request, timeout=120
                ) as source:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        target.write(chunk)
                        digest.update(chunk)
                        received += len(chunk)
                        if received > expected_size:
                            raise RuntimeError("Загруженный образ больше указанного манифеста")
                        progress = min(100, received * 100 // expected_size)
                        if progress >= last_progress + 10:
                            print(f"[i] Загрузка QCOW2: {progress}%")
                            last_progress = progress
            except urllib.error.HTTPError:
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead):
                if attempt == 2:
                    raise
                delay = 2 ** attempt
                print(f"[!] Сетевая ошибка загрузки; повтор через {delay} с.")
                time.sleep(delay)
                continue
            break
        if received != expected_size or digest.hexdigest() != expected_hash:
            raise RuntimeError("QCOW2 размер или SHA-256 не совпадает с манифестом")
        os.replace(temp_path, path)
        temp_path = None
        print("[i] Образ скачан и проверен по SHA-256.")
        return path
    except Exception as e:
        print(f"[!] Ошибка загрузки: {e}")
        raise
    finally:
        if temp_path:
            try:
                os.remove(temp_path)
            except OSError:
                pass

def _device_status_json_looks_valid(data):
    if not isinstance(data, dict):
        return False
    return any(
        k in data
        for k in ("deviceInfo", "performance", "id", "isLinked", "apiConnection", "name")
    )


def fetch_vm_device_status_json(vm_ip, timeout=10):
    """
    GET JSON с гостевого HTTP на :3004. Перебирает типичные пути: часто API на /,
    а не только на /public/device-status (иначе UI видит «порт мёртв» при живом сервисе).
    """
    from urllib.error import HTTPError

    paths = (
        "/public/device-status",
        "/device-status",
        "/api/public/device-status",
        "/api/device-status",
        "/",
    )
    last_err = None
    authorization_denied = False
    for path in paths:
        url = f"http://{vm_ip}:3004/" if path == "/" else f"http://{vm_ip}:3004{path}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "HighNetworkVM-Server/1.0", "Accept": "application/json,*/*"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            if not isinstance(data, dict):
                continue
            if path == "/" and not _device_status_json_looks_valid(data):
                continue
            return data
        except HTTPError as e:
            last_err = e
            if e.code in (401, 403):
                authorization_denied = True
            if e.code in (401, 403, 404, 405):
                continue
            raise
        except (json.JSONDecodeError, ValueError):
            continue
        except Exception:
            raise
    if authorization_denied:
        raise PermissionError("guest :3004 rejected device-status access; check the guest API key")
    if last_err is not None:
        raise last_err
    raise OSError("guest :3004 — ни один путь не вернул подходящий JSON")


def _nat_forward_bind(proto, host_port):
    return "127.0.0.1" if host_port == 3004 else NAT_HOST_BIND


def _nat_port_available(proto, bind_host, port):
    kind = socket.SOCK_STREAM if proto == "tcp" else socket.SOCK_DGRAM
    with socket.socket(socket.AF_INET, kind) as probe:
        try:
            probe.bind((bind_host, port))
            return True
        except OSError:
            return False


def resolve_nat_forwards():
    """Validate the fixed QEMU host-forward list without silently remapping ports."""
    for proto, host_port, _guest_port, description in NAT_FORWARDS:
        bind_host = _nat_forward_bind(proto, host_port)
        if not _nat_port_available(proto, bind_host, host_port):
            raise RuntimeError(
                f"Fixed QEMU NAT port is unavailable: {proto.upper()} {bind_host}:{host_port} "
                f"({description}). No fallback port was selected; check whether the port is "
                "in use or included in a Windows excluded-port range."
            )
    return list(NAT_FORWARDS)


def build_nat_netdev(gpu_sharing=False, forwards=None):
    selected_forwards = resolve_nat_forwards() if forwards is None else forwards
    forward_args = []
    for proto, host_port, guest_port, _ in selected_forwards:
        # Device-status API is consumed locally by gui_server; do not expose it on LAN.
        host_bind = _nat_forward_bind(proto, host_port)
        forward_args.append(f"hostfwd={proto}:{host_bind}:{host_port}-:{guest_port}")
    return ",".join(["user,id=net0", "dns=8.8.8.8"] + forward_args)

def ensure_nat_firewall_rules(forwards=None):
    print("[i] Настраиваю firewall для QEMU NAT...")
    for proto, host_port, _, desc in (forwards or NAT_FORWARDS):
        if host_port == 3004:
            continue
        rule = f"HighNetwork QEMU {desc} {proto.upper()} {host_port}"
        ps_run(f"Remove-NetFirewallRule -DisplayName '{rule}' -ErrorAction SilentlyContinue")
        if NAT_HOST_BIND == "127.0.0.1":
            continue
        ps_run(
            f"New-NetFirewallRule -DisplayName '{rule}' -Direction Inbound -Action Allow "
            f"-Protocol {proto.upper()} -LocalPort {host_port} "
            f"-RemoteAddress LocalSubnet -Profile Private"
        )

# =============================================
# QEMU
# =============================================

def _char_to_sendkey(c):
    """Преобразует символ в имя клавиши для QEMU sendkey."""
    if c in "0123456789":
        return c
    if "a" <= c <= "z":
        return c
    if "A" <= c <= "Z":
        return "shift-" + c.lower()
    if c == " ":
        return "spc"
    if c == "\n" or c == "\r":
        return "ret"
    return c.lower() if c.lower() in "minus equal backspace tab comma dot slash asterisk".split() else c

def _unlock_luks_via_monitor(password_bytearray, monitor_port):
    """Waits for QEMU startup, types the LUKS password via monitor, then wipes the buffer."""
    try:
        time.sleep(5)
        time.sleep(LUKS_UNLOCK_DELAY)
        try:
            mon = socket.create_connection(("127.0.0.1", monitor_port), timeout=5)
            mon.settimeout(2)
            _ = mon.recv(4096)
        except (socket.error, OSError) as e:
            print(f"[!] LUKS unlock: не удалось подключиться к монитору QEMU: {e}")
            return
        try:
            pw_str = password_bytearray.decode("utf-8", errors="replace")
            for c in pw_str:
                mon.sendall(f"sendkey {_char_to_sendkey(c)}\r\n".encode("utf-8"))
                try:
                    mon.recv(256)
                except socket.timeout:
                    pass
                time.sleep(0.08)
            time.sleep(0.2)
            for enter_cmd in (b"sendkey ret\r\n", b"sendkey kp_enter\r\n"):
                mon.sendall(enter_cmd)
                try:
                    mon.recv(256)
                except socket.timeout:
                    pass
                time.sleep(0.1)
            print("[i] LUKS: пароль разблокировки отправлен в консоль VM (ввод + Enter).")
        finally:
            mon.close()
    finally:
        for i in range(len(password_bytearray)):
            password_bytearray[i] = 0

def _qemu_stderr_filter(stream):
    """Читает stderr QEMU и выводит только строки без спама 'no scancode found for keysym'."""
    skip = b"no scancode found for keysym"
    try:
        for line in iter(stream.readline, b""):
            if skip not in line:
                sys.stderr.write(line.decode("utf-8", errors="replace"))
                sys.stderr.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass

def _build_qemu_cmd(qemu_exe, disk_path, net_args, qemu_args, accel=None):
    acc = (["-accel", accel] if accel else [])
    # QEMU's Windows build may fail to open its BIOS/firmware assets when its
    # inferred install prefix contains a non-ASCII user profile path. Pass the
    # bundled data directory explicitly, using an 8.3 path when available.
    qemu_data_dir = _path_for_qemu(os.path.join(os.path.dirname(qemu_exe), "share"))
    drive_path = _path_for_qemu(os.path.abspath(disk_path))
    return [qemu_exe] + acc + ["-L", qemu_data_dir] + qemu_args + ["-drive", f"file={drive_path},if=virtio"] + net_args

def _qemu_failure_details(proc):
    """Collect diagnostics from a QEMU process that has already exited."""
    if proc.stderr is None:
        return ""
    try:
        output = proc.stderr.read()
    except (OSError, ValueError):
        return ""
    return output.decode("utf-8", errors="replace").strip()[-2000:]

def _start_qemu_process(cmd, cwd):
    """Start the console-subsystem QEMU binary without opening a terminal window."""
    return subprocess.Popen(
        cmd,
        cwd=cwd,
        stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )

def launch_vm(qemu_exe, disk_path, qemu_args=None, gpu_sharing=False, gpu_backend="lupine"):
    monitor_port = int(os.environ.get("HIGHNET_QEMU_MONITOR_PORT", "0")) or random.randint(49152, 65535)
    luks_pw = None

    nat_forwards = resolve_nat_forwards()
    ensure_nat_firewall_rules(nat_forwards)
    net_args = [
        "-netdev",
        build_nat_netdev(gpu_sharing=gpu_sharing, forwards=nat_forwards),
        "-device", VM_NET_DEVICE,
    ]
    ssh_host_port = SSH_DEFAULT_HOST_PORT
    mode_text = "user-mode NAT"
    print(f"[i] QEMU user-mode NAT (VNC отключена, model={VM_NET_MODEL})")

    # HighNet network authorization is required for LUKS unlocks. Wait for a
    # locally-starting service
    # (for example Docker Desktop after logon) before creating the VM process.
    try:
        luks_pw = fetch_luks_password_waiting_for_api()
    except Exception as e:
        print(f"[!] LUKS authorization failed: {e}")
        return None, f"LUKS authorization failed: {e}"

    qemu_args = list(qemu_args or QEMU_ARGS)
    qemu_args += [
        "-display", "none",
        "-monitor", f"tcp:127.0.0.1:{monitor_port},server,nowait",
    ]

    # --- запускаем QEMU ---
    proc = None
    if QEMU_ACCEL_MODE in ("auto", "whpx"):
        cmd = _build_qemu_cmd(qemu_exe, disk_path, net_args, qemu_args, accel="whpx")
        print(f"[i] QEMU: WHPX")
        print("[debug] Starting QEMU with sensitive arguments redacted.")
        proc = _start_qemu_process(cmd, cwd=os.path.dirname(qemu_exe))
        # Проверяем, что процесс не завершился сразу после запуска.
        time.sleep(1.5)
        if proc.poll() is not None:
            rc = proc.returncode
            print(f"[!] QEMU WHPX упал (код {rc}).")
            failure_details = _qemu_failure_details(proc)
            if QEMU_ACCEL_MODE == "whpx":
                return None, f"QEMU WHPX exit {rc}: {failure_details}" if failure_details else f"QEMU WHPX exit {rc}"
            print("[i] Fallback на software emulation...")
            proc = None

    if proc is None:
        cmd = _build_qemu_cmd(qemu_exe, disk_path, net_args, qemu_args)
        print(f"[i] QEMU: software emulation")
        print("[debug] Starting QEMU with sensitive arguments redacted.")
        proc = _start_qemu_process(cmd, cwd=os.path.dirname(qemu_exe))
        time.sleep(1.5)
        if proc.poll() is not None:
            rc = proc.returncode
            failure_details = _qemu_failure_details(proc)
            print(f"[!] QEMU не запустился (код {rc}).")
            return None, f"QEMU exit {rc}: {failure_details}" if failure_details else f"QEMU exit {rc}"

    print(f"[i] QEMU PID={proc.pid} (VNC отключена)")
    print(f"[i] LUKS: пароль будет введён через QEMU monitor после ожидания {LUKS_UNLOCK_DELAY} с")

    # Читаем stderr QEMU в фоне, скрывая спам "no scancode found for keysym" (sendkey на Windows)
    if proc.stderr is not None:
        import threading
        _stderr_thread = threading.Thread(target=_qemu_stderr_filter, args=(proc.stderr,), daemon=True)
        _stderr_thread.start()

    state = {
        "proc": proc,
        "mode_text": mode_text,
        "vnc_port": "Отключена",
        "vm_ip": None,
        "ip_scan_running": False,
        "gpu_sharing": bool(gpu_sharing),
        "gpu_backend": gpu_backend if gpu_sharing else None,
        "gpu_rpc_address": (
            "10.0.2.2:14833" if gpu_backend in {"lupine", "both", "lupine+llama"} else f"127.0.0.1:{VM_RPC_CLIENT_PORT}"
        ) if gpu_sharing else None,
        "ssh_host_port": ssh_host_port,
    }

    t_luks = threading.Thread(target=_unlock_luks_via_monitor, args=(luks_pw, monitor_port), daemon=True)
    t_luks.start()

    return proc, state

# =============================================
# MAIN
# =============================================

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--highnet-rpc-supervisor":
        from rpc_supervisor import main as rpc_supervisor_main
        return rpc_supervisor_main(sys.argv[2:])
    if "--highnet-tui" in sys.argv[1:]:
        if not is_admin():
            print("[!] HighNet TUI needs administrator privileges. Open Windows Terminal as Administrator, then run this EXE again.")
            return 1
        return run_opentui_tui()
    global NO_GUI
    if "--no-gui" in sys.argv[1:]:
        NO_GUI = True

    if not is_admin():
        print("[!] Требуются права администратора.")
        sys.exit(1)

    runtime_dir = get_runtime_dir()
    bundle_dir  = get_bundle_dir()

    qemu_exe = os.path.join(bundle_dir, "qemu", "qemu-system-x86_64.exe")
    if not os.path.isfile(qemu_exe):
        print("[!] QEMU не найден.")
        sys.exit(1)

    disk_path = ensure_qcow2(runtime_dir)

    if NO_GUI:
        launch_lock = vm_launch_lock(timeout=240)
        rpc_control = None
        qemu_proc = None
        try:
            launch_lock.acquire()
            # The GUI and Task Scheduler serialize this check and resource
            # startup, so only one entry point can create the VM.
            existing, mode_text = find_running_qemu()
            if existing and existing.poll() is None:
                print(f"[i] VM уже запущена (PID={existing.pid}, режим={mode_text}). Ожидаем завершения.")
                launch_lock.release()
                existing.wait()
                return

            last = load_last_profile(runtime_dir)
            profile = {
                "ram_mb": last.get("ram_mb", DEFAULT_RAM_MB),
                "cpu_cores": last.get("cpu_cores", DEFAULT_CPU_CORES),
                "disk_gb": last.get("disk_gb"),
                "gpu_sharing": last.get("gpu_sharing") is True,
                # Match GUI behavior: GPU sharing always probes and starts
                # both independent services, regardless of stale profile data.
                "gpu_backend": "auto",
            }
            try:
                resize_qcow2_if_needed(bundle_dir, disk_path, profile.get("disk_gb"))
            except Exception as e:
                print(f"[!] Disk resize пропущен: {e}")
            qemu_args = ["-m", str(profile["ram_mb"]), "-smp", str(profile["cpu_cores"])]
            if profile["gpu_sharing"]:
                try:
                    from gui_server import _start_gpu_services
                    _rpc_proc, rpc_info, rpc_control = _start_gpu_services(
                        bundle_dir, profile["gpu_backend"]
                    )
                    print(
                        "[i] GPU RPC автозапуск: {} ({})".format(
                            rpc_info.get("backend", "GPU"),
                            ", ".join(rpc_info.get("devices", [])),
                        )
                    )
                except Exception as e:
                    print(f"[!] GPU RPC не запустился; VM не будет запущена: {e}")
                    sys.exit(1)
            result = launch_vm(
                qemu_exe,
                disk_path,
                qemu_args=qemu_args,
                gpu_sharing=profile["gpu_sharing"],
                gpu_backend=rpc_info.get("transport", profile["gpu_backend"]) if profile["gpu_sharing"] else profile["gpu_backend"],
            )
            if result and result[0]:
                qemu_proc, _vm_st = result
                if rpc_control is not None:
                    pid_tmp = rpc_control["pid_file"] + ".tmp"
                    with open(pid_tmp, "w", encoding="ascii") as pid_file:
                        pid_file.write(str(qemu_proc.pid))
                    os.replace(pid_tmp, rpc_control["pid_file"])
                # The lock protects only launch. Once QEMU and its RPC session
                # are discoverable, the competing launcher can attach to them.
                launch_lock.release()
                qemu_proc.wait()
            elif result:
                detail = result[1]
                if detail.startswith("LUKS authorization failed:"):
                    print(f"[!] {detail}")
                else:
                    print(f"[!] QEMU не запустился: {detail}")
        finally:
            launch_lock.release()
            # Normally the supervisor sees QEMU exit itself. This also handles
            # QEMU startup failures, while preserving RPC if this parent exits
            # unexpectedly during a still-running VM.
            if rpc_control is not None and (
                qemu_proc is None or qemu_proc.poll() is not None
            ):
                from gui_server import _stop_gpu_supervisor
                _stop_gpu_supervisor(rpc_control)
    else:
        run_webview_gui()

if __name__ == "__main__":
    main()
