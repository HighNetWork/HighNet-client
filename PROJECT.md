# HighNet client project overview

HighNet Client is software for node operators who provide compute resources to
the HighNet DePIN network. It configures and manages the local Linux virtual
machine, presents status in a GUI or terminal UI, and can expose supported GPU
compute backends to the guest.

## Main components

- `start_vm.py` and `gui_server.py`: Windows launcher and local GUI controller.
- `frontend/`: React and TypeScript desktop/web interface.
- `tui/`: terminal interface and its tests.
- `linux/highnet_linux/`: Linux and macOS client backend.
- `packaging/`, `linux/packaging/`, and `macos/packaging/`: platform release
  tooling.
- `device_identity.py` and `linux/highnet_linux/identity.py`: client-side
  device identity and protected credential handling.

## Network and data boundaries

The client keeps VM images and runtime data in user-configurable data
directories. Device credentials are stored locally using platform-appropriate
protection. Production credentials, private keys, enrollment tokens, VM images,
and operator data must not be committed to this repository.

The client connects to HighNet network services using its runtime configuration.
Only client-side integration belongs here; network operator services and their
deployment materials are maintained separately and are not part of this source
repository.

## Supported platforms

The repository includes Windows and Linux GUI/TUI clients and a macOS package
path. See the platform-specific README files and release notes for current
build requirements and compatibility limits.

## License

No license is granted for this source. All rights are reserved by HighNetWork;
use, reproduction, modification, or distribution requires prior written
permission from the rights holder.
