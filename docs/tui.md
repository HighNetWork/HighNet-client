# HighNet TUI edition

HighNet's terminal interface is a separate single-file Windows x64 build,
`dist-single/HighNetTUI.exe`. It uses OpenTUI and the same Python API, GPU
preflight, QEMU, and RPC supervisor code as the GUI edition. It is an alternative
interface, not a second VM or GPU backend implementation.

## Build

Install Bun 1.3.14 or newer on the build machine, then run:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build-single.ps1 -Variant TUI
```

The build runs the OpenTUI tests and creates a standalone Windows x64 runtime;
the target PC does not need Bun, Python, or OpenTUI DLLs installed separately.
The existing GUI command remains unchanged:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build-single.ps1
```

GUI and TUI payloads extract into separate per-user runtime directories while
sharing the same persistent HighNet data/profile location. The TUI executable
contains its OpenTUI native dependency notices.
For redirected or isolated runtime placement, set `HIGHNET_RUNTIME_ROOT` to a
writable base directory before starting either variant. Without it, GUI and
TUI use their normal separate runtime directories.

## Use

Run `HighNetTUI.exe` from a Windows terminal or launch it directly. It starts a
loopback-only API backend without opening the WebView GUI, then opens the
terminal interface. The TUI shows the GPU preflight as candidates; actual
backend readiness is confirmed only when the services start.

Keyboard controls:

- `↑` / `↓`: select a setting
- `←` / `→`: adjust RAM, CPU cores, or disk size within host limits
- `Space` / `Enter`: toggle the selected option or activate an action
- `g`: toggle GPU sharing when preflight found a candidate
- `d`: open detailed GPU preflight diagnostics; `↑` / `↓` scroll, `g` toggles sharing, `b` returns
- `a`: toggle Windows autostart
- `v`: cycle Auto / GUI-supported languages and save the shared language preference
- `s`: open VM status, GPU service state, device connection and performance metrics
- `l`: open the separate VM log viewer; use `↑` / `↓`, `PgUp` / `PgDn`, `Home` / `End` to navigate
- `b` / `Esc`: leave status/log view and return to setup
- `o`: open the Telegram device-pairing link from VM status when a device ID is available
- `x`: request VM stop; `y` / `Enter` confirms, `n` / `Esc` cancels
- `q`: exit when idle; if VM start/run is active, confirm stopping before exit

## Interface structure

The OpenTUI view is composed from native terminal renderables: a persistent
application header and key-hint footer, a scrollable content viewport, and
independent bordered cards for setup, status, GPU diagnostics, and logs. Cards
stack on narrow terminals and use a two-column layout when there is enough
width. The content viewport supports keyboard paging and terminal mouse-wheel
scrolling; logs remain full-width and follow new entries when already at the
bottom. API/launch lifecycle logic remains separate from the presentation
layer so the UI does not create or stop backend processes implicitly.

The TUI can recover the status UI for a QEMU session owned by a previous TUI
runtime. It starts only an API controller and reuses the recorded QEMU/RPC
supervisor; it does not start duplicate VM/GPU services. A GUI-owned or
unidentified QEMU session is never attached: the TUI shows a conflict and
leaves it untouched. When recovering a TUI-owned VM, the single-file launcher
uses a separate versioned runtime so it never overwrites files held by the
running session. Do not run GUI and TUI sessions concurrently.

The TUI UI process owns its local API while open. Closing it after stopping the
VM exits normally. If the TUI or its host is forcibly terminated while a VM is
running, detached QEMU/RPC services may continue; use the GUI edition or start
the TUI host again only after confirming the prior session has stopped.
