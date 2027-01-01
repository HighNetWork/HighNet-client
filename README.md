# HighNet Client

This repository contains the HighNet client for operating compute resources on
the HighNet DePIN network. It includes the Windows, Linux and macOS launchers,
GUI/TUI, packaging and release workflows. It does not contain the network's
server implementation.

## Client capabilities

- Configure and manage a Linux virtual machine through QEMU.
- Download and verify the required VM image when it is not already present.
- Use authenticated device enrollment and encrypted device-specific operations
  when connecting to HighNet network services.
- Optionally provide GPU compute through supported LUPINE and llama.cpp backends.

## Release downloads

Release packages, when published, will be listed on the [GitHub Releases page](https://github.com/HighNetWork/HighNet-client/releases).
Verify the published SHA-256 checksums before installing. Current packages may
not be digitally signed.

## Development

For Python development:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

For Linux packaging, build from a Debian-family or Fedora-family Linux host:

```sh
bash linux/packaging/build-deb.sh
bash linux/packaging/build-rpm.sh
```

Windows release packaging is driven by `packaging/build-single.ps1`. The TUI
source and tests are under `tui/`; GUI sources are under `frontend/`.

## Scope and security

This repository is for the HighNet client. Do not add network operator services,
production credentials, private keys, enrollment tokens, VM images, or user data
to source control. Configure client connectivity using the documented runtime
settings and trusted deployment channels.

## License

No license is granted for this repository. All rights are reserved by
HighNetWork. You may not use, reproduce, modify, or distribute this software
without prior written permission from the rights holder.
