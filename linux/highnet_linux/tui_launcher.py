from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


API_URL = os.environ.get(
    "HIGHNET_API_URL",
    f"http://127.0.0.1:{os.environ.get('HIGHNET_GUI_PORT', '8765')}",
).rstrip("/")
def _tui_runtime() -> str:
    configured = os.environ.get("HIGHNET_TUI_RUNTIME")
    if configured:
        return configured
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        return str(Path(bundle_root) / "highnet-tui-runtime")
    return "/opt/highnet/highnet-tui-runtime"


def _api_ready() -> bool:
    try:
        with urllib.request.urlopen(API_URL + "/api/session", timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def main() -> int:
    runtime = _tui_runtime()
    if sys.argv[1:]:
        os.execv(runtime, [runtime, *sys.argv[1:]])
    if not _api_ready():
        environment = dict(os.environ)
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root:
            server_command = [str(Path(sys.executable).parent / "highnet-server"), "--no-browser"]
            environment["HIGHNET_FRONTEND_DIR"] = str(Path(bundle_root) / "frontend")
            environment["HIGHNET_TUI_RUNTIME"] = _tui_runtime()
        else:
            server_command = [sys.executable, "-m", "highnet_linux", "--no-browser"]
            environment["PYTHONPATH"] = "/opt/highnet/linux:/opt/highnet" + (":" + environment["PYTHONPATH"] if environment.get("PYTHONPATH") else "")
            environment["HIGHNET_FRONTEND_DIR"] = "/opt/highnet/frontend"
        environment["HIGHNET_GUI_PORT"] = str(urlsplit(API_URL).port or 8765)
        try:
            subprocess.Popen(
                server_command,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            print(f"Could not start HighNet API: {exc}", file=sys.stderr)
            return 1
        for _ in range(40):
            if _api_ready():
                break
            time.sleep(.25)
        else:
            print("HighNet API did not become ready at " + API_URL, file=sys.stderr)
            return 1
    os.environ["HIGHNET_API_URL"] = API_URL
    os.execv(runtime, [runtime, *sys.argv[1:]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
