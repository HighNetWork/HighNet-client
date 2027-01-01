from __future__ import annotations

import os
import sys
from pathlib import Path


def main() -> int:
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    os.environ.setdefault("HIGHNET_FRONTEND_DIR", str(bundle_root / "frontend"))
    os.environ.setdefault("HIGHNET_TUI_RUNTIME", str(bundle_root / "highnet-tui-runtime"))
    metal_roots = (
        bundle_root / "metal-runtime",
        bundle_root / "Frameworks" / "metal-runtime",
        bundle_root / "Resources" / "metal-runtime",
        bundle_root.parent / "Resources" / "metal-runtime",
    )
    metal_root = next((root for root in metal_roots if (root / "MANIFEST.json").is_file()), metal_roots[0])
    os.environ.setdefault("HIGHNET_METAL_RUNTIME_DIR", str(metal_root))
    command = Path(sys.argv[0]).name
    if command == "highnet-tui":
        from highnet_linux.tui_launcher import main as tui_main

        return tui_main()
    if command == "highnet-vm" and not sys.argv[1:]:
        sys.argv.append("start")
    from highnet_linux.__main__ import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
