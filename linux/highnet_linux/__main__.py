from __future__ import annotations

import argparse
import os
import shlex
import signal
import sys
import threading
import time
import webbrowser

from werkzeug.serving import make_server

from .app import create_app
from .paths import data_dir
from .vm import manager


def main() -> int:
    if sys.platform == "darwin":
        environment_file = data_dir() / "highnet.env"
        try:
            for raw_line in environment_file.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[7:].lstrip()
                key, separator, value = line.partition("=")
                if separator and key.strip() in {"HIGHNET_NODE_API_URL", "HIGHNET_DEVICE_CA_SHA256"}:
                    try:
                        tokens = shlex.split(value, comments=True, posix=True)
                    except ValueError:
                        continue
                    if tokens:
                        os.environ.setdefault(key.strip(), tokens[0])
        except OSError:
            pass
    parser = argparse.ArgumentParser(prog="highnet-gui")
    parser.add_argument("--open-browser", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("HIGHNET_GUI_PORT", "8765")))
    parser.add_argument("command", nargs="?", choices=("start", "stop"))
    args = parser.parse_args()
    if args.command == "stop":
        manager.stop()
        return 0
    if args.command == "start":
        ok, error = manager.start(manager.load_profile())
        if not ok:
            print(error, file=sys.stderr)
            return 1
        while manager.status()["running"] is False and manager.status()["launch_done"] is False:
            time.sleep(.5)
        if not manager.status()["running"]:
            print("VM failed to start; inspect HighNet GUI logs", file=sys.stderr)
            return 1
        while manager.status()["running"]:
            time.sleep(1)
        return 0

    static_dir = os.environ.get("HIGHNET_FRONTEND_DIR")
    if not static_dir:
        static_dir = str(data_dir() / "frontend")
    server = make_server(args.host, args.port, create_app(static_dir=static_dir), threaded=True)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"HighNet GUI: {url}", flush=True)
    if args.open_browser and not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            if os.environ.get("HIGHNET_STOP_VM_ON_EXIT") == "1":
                manager.stop()
        return 0

    if sys.platform == "darwin" and not args.no_browser:
        import webview

        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            webview.create_window("HighNet — управление узлом", url, min_size=(960, 640))
            webview.start()
        finally:
            server.shutdown()
            server_thread.join(timeout=5)
            if os.environ.get("HIGHNET_STOP_VM_ON_EXIT") == "1":
                manager.stop()
        return 0

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        if os.environ.get("HIGHNET_STOP_VM_ON_EXIT") == "1":
            manager.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
