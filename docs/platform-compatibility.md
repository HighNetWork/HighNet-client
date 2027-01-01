# Host and GPU compatibility

This document separates configurations actually tested from code-level targets.
Probe success means a backend enumerated a device; it is not a guarantee that
every model, driver feature, or GPU workload will work.

## Host operating systems

| Host | Status |
| --- | --- |
| Windows 11 x64, build 22621 | Tested on the development host. |
| Windows 10 x64 | Not validated as a complete HighNet configuration. QEMU 10 WHPX is tested upstream from Windows 10 2004; WebView2's current supported Windows 10 floor is version 1709. Windows 10 22H2 is a reasonable minimum target for a separate compatibility test, not a current HighNet certification. |
| Windows 7 / 8 / 8.1 | Unsupported for the current package. The app is built with Python 3.12 and current WebView2/pywebview dependencies; WebView2 has no current security-supported runtime on Windows 7/8. |
| Windows ARM64 | Unsupported/unverified. The packaged QEMU, LUPINE server, and llama.cpp runtimes are Windows x64. |
| macOS 13+ x86_64 / arm64 | GUI and TUI are packaged separately from the Windows launcher. QEMU must be installed on the host. Intel uses HVF when available; Apple Silicon emulates the x86_64 guest with TCG. Host GPU sharing is unavailable. See `macos/README.md` and the matching release asset for the tested build. |
| Linux host | Use the separate backend and DEB/RPM packages described in `linux/README.md`. |

Recommended deployment target is **Windows 11 x64**. Do not treat the
development host's Windows 11 test as proof that all Windows 11 releases or
driver combinations work. QEMU WHPX requires the Windows Hypervisor Platform
feature and CPU virtualization; if WHPX cannot start, HighNet attempts QEMU TCG
software emulation, which is much slower.

## CPU architecture

- The supported host target is **x86_64 (AMD64)**. Both Intel and AMD x64 CPUs
  are in scope; there is no 32-bit host package.
- The development host's Intel Core i5-4460 (Haswell, 4 cores) has been used for
  the QEMU and llama.cpp runtime tests. This is not a published minimum CPU
  requirement.
- The llama.cpp runtime contains multiple CPU backend DLLs (including generic
  x64, SSE4.2, Haswell, Skylake-X, Zen 4 and others) for runtime dispatch. The
  LUPINE server is a separate x64 binary. A CPU variant appearing in the bundle
  does not certify every CPU model or instruction set.
- ARM64 Windows, Apple Silicon as host, and 32-bit x86 are not validated.

## GPU backends

GPU sharing probes LUPINE and llama.cpp independently. `/api/config` returns a
preflight `candidate`/`unavailable` result for each route; candidate means
enumerated and statically eligible, not yet running. `/api/start` rejects GPU
sharing if neither route has a candidate. At runtime, the state API/UI reports
each backend's `ready`/`unavailable` state, devices, excluded adapters, and
failure reason. A listener-ready status does not certify every model kernel.

| Backend | GPU/API scope | Current limits |
| --- | --- | --- |
| LUPINE PR #615 Windows bundle | Native Windows server using NVIDIA CUDA Driver API; CUDA toolkit family 11.8. | The pinned build currently gates NVIDIA devices to compute capability 3.5–9.0 and driver 522.06+. Eligible devices are passed through `CUDA_VISIBLE_DEVICES`, so an unsupported secondary adapter does not hide a supported one. The gate is a compatibility heuristic, not exhaustive device certification. |
| llama.cpp CUDA | Bundled llama.cpp b13070 CUDA 12.4 runtime. | NVIDIA only. The selector conservatively accepts compute capability 5.0–9.0 for this CUDA 12.4 package and filters other NVIDIA ordinals. CUDA's Windows minor-compatibility floor is 528.33 (551.61 is the CUDA 12.4 release driver); actual backend probing remains required. Startup enumeration is not a model inference test. |
| llama.cpp Vulkan | Bundled llama.cpp b13070 Vulkan runtime. | Intended for Vulkan-capable NVIDIA, AMD, or Intel adapters with working Windows Vulkan drivers. AMD and Intel physical adapters have not been tested on this development host; report them as unverified until hardware tests pass. |

The host test GPU is an NVIDIA GeForce GTX 1050 Ti, compute capability 6.1,
driver 560.94, 4096 MiB. LUPINE completed a CUDA vector-add smoke test on it.
The Vulkan probe on this same host saw the GTX 1050 Ti only; this does not
validate AMD/Intel Vulkan.

There is **no configured minimum VRAM**. The 4-GiB test only verifies a small
vector-add, not large model workloads. Concurrent applications and the two
RPC services share the same physical GPU memory and compute resources.

LUPINE is a CUDA driver-API transport, not a Vulkan translation layer. Upstream
HIP/ROCm development does not make the pinned Windows CUDA bundle an AMD LUPINE
build. Do not advertise AMD-through-LUPINE until a Windows HIP server/client
bundle and hardware integration tests exist.

## Linux guest

The packaged LUPINE client is Linux x86_64 and is built for the Ubuntu 24.04
guest package. Its installer requires x86_64 and glibc 2.28 or newer, runs as
root, and installs the PR #615 libraries side-by-side with the existing client.
Other Linux distributions/versions are not validated against the complete
guest image and installer. Linux ARM64 guest is unsupported by this archive.

## Test and release policy

Before adding an OS/GPU combination to the supported list, record the exact
OS build, CPU model, GPU model(s), driver versions, backend probe output, and a
representative end-to-end GPU workload. Keep "detected" and "tested" status
separate. Current release tests are in `docs/lupine.md` and the Python suite.

References:

- [QEMU 10 WHPX requirements](https://www.qemu.org/docs/master/system/whpx.html)
- [Python 3.12 Windows requirements](https://docs.python.org/3.12/using/windows.html)
- [CUDA 12.4 release notes and driver compatibility](https://docs.nvidia.com/cuda/archive/12.4.0/cuda-toolkit-release-notes/)
- [Microsoft WebView2 supported Windows versions](https://learn.microsoft.com/en-us/microsoft-edge/webview2/)
- [Pinned LUPINE Windows CUDA build workflow](https://raw.githubusercontent.com/lupinemachines/lupine/a619857296df510f8f9055b8e1705339c81646f7/.github/workflows/build-windows-server-exe.yml)
