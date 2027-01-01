# LUPINE GPU sharing

## Runtime design

- Enabling GPU sharing attempts both Windows-native LUPINE Server and `llama.cpp RPC` independently under one supervisor. LUPINE remains the primary CUDA-over-RPC option for supported NVIDIA devices; llama.cpp selects CUDA or Vulkan after probing available GPUs. Failure or incompatibility of one does not prevent the other from starting.
- The packaged server is based on PR #615 head `a619857296df510f8f9055b8e1705339c81646f7`, built for the CUDA 11.8 toolchain family. Its SHA-256 is pinned in `lupine_rpc.py` and checked before launch.
- `start_vm.spec` packages the verified Windows server and matching Linux client archive. The host manager does not download the incompatible v2.3.6 server at runtime.
- The host-specific Windows VMM adaptation dynamically reserves a 256-GiB CUDA virtual-address window and tracks disjoint per-connection arenas. The PR's fixed VA hint fails on the GTX 1050 Ti / driver 560.94. The adaptation and its rationale are recorded in `lupine-runtime/BUILDINFO.txt`.
- QEMU keeps its existing user-mode SLIRP NIC. The guest connects to `10.0.2.2:14833`; no `hostfwd` is added.
- The firewall allow rule is scoped to the bundled server executable, TCP port 14833, the SLIRP guest address `10.0.2.15`, and loopback.
- `rpc_supervisor.py` owns each available service for the QEMU lifetime, observes LUPINE guest connections, and retries up to three LUPINE server restarts if it exits while QEMU remains alive. Partial service availability is surfaced separately in the API/UI.
- Windows continues using its original NVIDIA driver and `C:\Windows\System32\nvcuda.dll`; no PCIe passthrough is involved.

## Guest client

The installed official v2.3.6 client uses a newer H2 compression mode than the PR #615 server. Use the matching, SHA-256-pinned client bundle `guest-tools/lupine-client-pr615-cuda-11.8.0-ubuntu24.04-x86_64.zip`; do not combine it with the v2.3.6 client. Copy this archive beside `guest-tools/install-lupine-client.sh` in the guest and run the installer as root. It places PR libraries and their runtime dependencies side-by-side under `/opt/lupine/pr615/lib`, keeps `/opt/lupine/lib` intact, and configures `lupine-run` to prefer the matching client.

The endpoint is:

```sh
LUPINE_SERVER=10.0.2.2:14833
```

For this host's current guest client build, launch a CUDA application with:

```sh
LD_LIBRARY_PATH=/opt/lupine/pr615/lib:/opt/lupine/lib \
LUPINE_SERVER=10.0.2.2:14833 \
python3 your_cuda_app.py
```

The CUDA driver shim forwards Driver API calls. CUDA applications still need their own compatible CUDA runtime/framework libraries in the guest; the shim does not provide PCIe, Vulkan, OpenGL, or DirectX devices.

## Validation

- Windows-native LUPINE Server built from the PR #615 base source plus the documented dynamic-VA adaptation.
- Linux guest loaded the matching PR client and completed CUDA vector-add on the host GTX 1050 Ti: `vector_add: PASS (256 elements; last=765.0)`.
- `gui_server._start_gpu_services` launched the bundled server through `rpc_supervisor.py` and attached its lifetime to the already-running QEMU PID without restarting QEMU.
- The Windows host remained able to query and use the GTX 1050 Ti (driver 560.94); the original system `nvcuda.dll` remained signed and unchanged.
- Project backend/autostart/supervisor tests pass: `python -m pytest -q` (63 passed).
- Full build source hash, local patch, server/client hashes, logs, and test output are recorded under `D:\highnet-lupine-pr615`.
