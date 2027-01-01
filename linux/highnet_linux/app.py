from __future__ import annotations

import hmac
import json
import os
import plistlib
import secrets
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from flask import Flask, jsonify, request, send_from_directory

from .paths import config_dir, data_dir, ensure_directories
from .vm import manager

LANGUAGES = {"auto", "ru", "en", "de", "es", "fr", "zh"}


def _autostart_path() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "LaunchAgents" / "com.highnet.vm.plist"
    configured = os.environ.get("XDG_CONFIG_HOME")
    root = Path(configured).expanduser() if configured else Path.home() / ".config"
    return root / "systemd" / "user" / "highnet-vm.service"


def _autostart_enabled() -> bool:
    unit = _autostart_path()
    return unit.is_file() and (config_dir() / "autostart-enabled").exists()


def _set_macos_autostart(enabled: bool, unit: Path) -> tuple[bool, str | None]:
    marker = config_dir() / "autostart-enabled"
    domain = f"gui/{os.getuid()}"
    label = "com.highnet.vm"
    try:
        unit.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if enabled:
            if getattr(sys, "frozen", False):
                command = str(Path(sys.executable).parent / "highnet-vm")
                arguments = [command, "start"]
            else:
                arguments = [sys.executable, "-m", "highnet_linux", "start"]
            environment = {"HIGHNET_DATA_DIR": str(data_dir())}
            for key in ("HIGHNET_NODE_API_URL", "HIGHNET_DEVICE_CA_SHA256"):
                if os.environ.get(key):
                    environment[key] = os.environ[key]
            payload = {
                "Label": label,
                "ProgramArguments": arguments,
                "RunAtLoad": True,
                "KeepAlive": False,
                "ProcessType": "Background",
                "EnvironmentVariables": environment,
                "StandardOutPath": str(data_dir() / "autostart.log"),
                "StandardErrorPath": str(data_dir() / "autostart.log"),
            }
            unit.write_bytes(plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True))
            os.chmod(unit, 0o600)
            result = subprocess.run(["/bin/launchctl", "bootstrap", domain, str(unit)], capture_output=True, text=True, timeout=10)
            if result.returncode != 0 and "already bootstrapped" not in result.stderr.lower():
                unit.unlink(missing_ok=True)
                return False, result.stderr.strip() or "Could not register the HighNet login item"
            marker.touch(mode=0o600, exist_ok=True)
            return True, None
        subprocess.run(["/bin/launchctl", "bootout", f"{domain}/{label}"], capture_output=True, text=True, timeout=10)
        marker.unlink(missing_ok=True)
        unit.unlink(missing_ok=True)
        return True, None
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return False, str(exc)


def _set_autostart(enabled: bool) -> tuple[bool, str | None]:
    unit = _autostart_path()
    if sys.platform == "darwin":
        return _set_macos_autostart(enabled, unit)
    try:
        unit.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if enabled:
            unit.write_text(
                "[Unit]\nDescription=HighNet Linux VM\nAfter=network-online.target\n\n"
                "[Service]\nType=simple\n"
                f"Environment=HIGHNET_DATA_DIR={data_dir()}\n"
                "EnvironmentFile=-/etc/highnet/highnet.env\n"
                "ExecStart=/usr/bin/highnet-vm start\n"
                "ExecStop=/usr/bin/highnet-vm stop\n\n"
                "[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )
            enabled_marker = config_dir() / "autostart-enabled"
            enabled_marker.touch(mode=0o600, exist_ok=True)
            result = subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                result = subprocess.run(["systemctl", "--user", "enable", "highnet-vm.service"], capture_output=True, text=True, timeout=10)
            if result.returncode != 0:
                enabled_marker.unlink(missing_ok=True)
                unit.unlink(missing_ok=True)
                subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, text=True, timeout=10)
                return False, result.stderr.strip() or "systemd user manager is unavailable"
        else:
            (config_dir() / "autostart-enabled").unlink(missing_ok=True)
            subprocess.run(["systemctl", "--user", "disable", "--now", "highnet-vm.service"], capture_output=True, text=True, timeout=10)
            unit.unlink(missing_ok=True)
        return True, None
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def create_app(static_dir: str | None = None, gui_token: str | None = None) -> Flask:
    ensure_directories()
    static_root = Path(static_dir).resolve() if static_dir else None
    app = Flask(__name__, static_folder=None)
    app.config["HIGHNET_GUI_TOKEN"] = gui_token or secrets.token_urlsafe(32)

    @app.before_request
    def secure_api():
        if not request.path.startswith("/api/"):
            return None
        host = request.host
        hostname = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        if hostname.lower() not in {"127.0.0.1", "localhost", "::1"}:
            return jsonify({"error": "loopback Host required"}), 403
        origin = request.headers.get("Origin")
        if origin:
            try:
                parsed = urlsplit(origin)
            except ValueError:
                return jsonify({"error": "invalid Origin"}), 403
            if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.username or parsed.password:
                return jsonify({"error": "untrusted Origin"}), 403
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            supplied = request.headers.get("X-HighNet-GUI-Token", "")
            if not supplied or not hmac.compare_digest(supplied, app.config["HIGHNET_GUI_TOKEN"]):
                return jsonify({"error": "GUI authorization required"}), 403
        return None

    @app.after_request
    def secure_response(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers.pop("Access-Control-Allow-Origin", None)
        return response

    @app.get("/api/session")
    def session():
        return jsonify({"token": app.config["HIGHNET_GUI_TOKEN"]})

    @app.get("/")
    def index():
        if static_root and (static_root / "index.html").is_file():
            return send_from_directory(static_root, "index.html")
        return "HighNet frontend is missing; install highnet-frontend or build frontend/dist.", 503

    @app.get("/<path:asset>")
    def static_asset(asset: str):
        if static_root and (static_root / asset).is_file():
            return send_from_directory(static_root, asset)
        return "", 404

    @app.get("/api/config")
    def config():
        return jsonify(manager.config())

    @app.get("/api/status")
    def status():
        return jsonify(manager.status())

    @app.post("/api/profile")
    def save_profile():
        data = request.get_json(silent=True)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            return jsonify({"ok": False, "error": "Profile must be a JSON object"}), 400
        if any(key in data and type(data[key]) is not int for key in ("ram_mb", "cpu_cores", "disk_gb")):
            return jsonify({"ok": False, "error": "RAM, CPU, and disk values must be integers"}), 400
        if "gpu_sharing" in data and not isinstance(data["gpu_sharing"], bool):
            return jsonify({"ok": False, "error": "gpu_sharing must be a boolean"}), 400
        config = manager.config()
        current = dict(config["last"])
        for key in ("ram_mb", "cpu_cores", "disk_gb"):
            if key in data:
                limits = config["limits"][key]
                current[key] = max(limits["min"], min(limits["max"], data[key]))
        if "gpu_backend" in data:
            if not isinstance(data["gpu_backend"], str) or data["gpu_backend"] not in {"auto", "llama", "lupine"}:
                return jsonify({"ok": False, "error": "Unsupported GPU backend"}), 400
            current["gpu_backend"] = data["gpu_backend"]
        if "gpu_sharing" in data:
            requested_gpu = data["gpu_sharing"] is True
            if requested_gpu:
                compatibility = manager.config()["gpu_compatibility"]
                backend = current.get("gpu_backend", "lupine")
                available = compatibility["backends"].get("llama", {}).get("state") == "candidate" if backend == "llama" else compatibility["backends"].get("lupine", {}).get("state") == "candidate" if backend == "lupine" else compatibility["can_start"]
                if not available:
                    return jsonify({"ok": False, "error": f"GPU sharing is unavailable: the selected {backend} backend is not ready."}), 409
            current["gpu_sharing"] = requested_gpu
        else:
            current.setdefault("gpu_sharing", False)
        manager.save_profile(current)
        return jsonify({"ok": True})

    @app.post("/api/start")
    def start():
        data = request.get_json(silent=True)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            return jsonify({"ok": False, "error": "Start options must be a JSON object"}), 400
        if any(key in data and type(data[key]) is not int for key in ("ram_mb", "cpu_cores", "disk_gb")):
            return jsonify({"ok": False, "error": "RAM, CPU, and disk values must be integers"}), 400
        if "gpu_sharing" in data and not isinstance(data["gpu_sharing"], bool):
            return jsonify({"ok": False, "error": "gpu_sharing must be a boolean"}), 400
        if "gpu_backend" in data and (not isinstance(data["gpu_backend"], str) or data["gpu_backend"] not in {"auto", "llama", "lupine"}):
            return jsonify({"ok": False, "error": "Unsupported GPU backend"}), 400
        ok, error = manager.start(data)
        return (jsonify({"ok": ok, **({"error": error} if error else {})}), 200 if ok else 409)

    @app.post("/api/stop")
    def stop():
        threading.Thread(target=manager.stop, daemon=True).start()
        return jsonify({"ok": True})

    @app.get("/api/device-status")
    def device_status():
        authorization_denied = False
        for path in ("/public/device-status", "/device-status", "/api/public/device-status", "/api/device-status", "/"):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:3004{path}", timeout=3) as response:
                    data = json.loads(response.read().decode("utf-8"))
                if isinstance(data, dict):
                    data["available"] = True
                    return jsonify(data)
            except HTTPError as exc:
                if exc.code in (401, 403):
                    authorization_denied = True
                continue
            except Exception:
                continue
        if authorization_denied:
            return jsonify({"available": False, "reason": "auth_required"})
        return jsonify({"available": False, "reason": "unreachable"})

    @app.route("/api/language", methods=["GET", "POST"])
    def language():
        path = config_dir() / "ui-preferences.json"
        if request.method == "GET":
            try:
                value = json.loads(path.read_text(encoding="utf-8")).get("language")
            except (OSError, ValueError, AttributeError):
                value = None
            return jsonify({"language": value if value in LANGUAGES else None})
        value = (request.get_json(silent=True) or {}).get("language")
        if value not in LANGUAGES:
            return jsonify({"ok": False, "error": "Unsupported language"}), 400
        path.write_text(json.dumps({"language": value}), encoding="utf-8")
        os.chmod(path, 0o600)
        return jsonify({"ok": True})

    @app.route("/api/autostart", methods=["GET", "POST"])
    def autostart():
        if request.method == "GET":
            return jsonify({"enabled": _autostart_enabled()})
        ok, error = _set_autostart(bool((request.get_json(silent=True) or {}).get("enabled")))
        return (jsonify({"ok": ok, "enabled": _autostart_enabled(), **({"error": error} if error else {})}), 200 if ok else 500)

    @app.post("/api/notify-vm-ready")
    def notify_ready():
        # Desktop notifications are intentionally optional; avoid adding a hard
        # dependency on a particular Linux notification daemon.
        return jsonify({"ok": True})

    return app
