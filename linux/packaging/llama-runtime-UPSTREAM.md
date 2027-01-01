# Bundled llama.cpp RPC runtime for Linux

- Upstream: https://github.com/ggml-org/llama.cpp
- Release: `b13070`
- Target: Ubuntu x86_64 release builds (usable by supported Debian/Fedora x86_64 hosts)
- Bundled backends: CUDA 12.8 for NVIDIA and Vulkan for NVIDIA/AMD/Intel.
- CUDA runtime libraries are included in the CUDA directory; the NVIDIA kernel
  driver and Vulkan ICD/driver must still be provided by the host OS.
- Backend selection probes each bundled `ggml-rpc-server --help` output. CUDA
  is preferred when it enumerates a GPU; Vulkan is the fallback.
- Package build verifies upstream archive size and SHA-256. The generated
  `MANIFEST.json` also pins each staged RPC server executable hash.
- The RPC server binds only to `127.0.0.1:50052`; QEMU user-mode networking
  exposes it only to the VM at `10.0.2.100:50052` using `guestfwd`.
- Upstream license is included as `LICENSE`.
