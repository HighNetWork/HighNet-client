# Bundled llama.cpp RPC runtime

- Upstream: https://github.com/ggml-org/llama.cpp
- Release: `b13070`
- Windows x64 package: `llama-b13070-bin-win-vulkan-x64.zip`
- Release URL: https://github.com/ggml-org/llama.cpp/releases/download/b13070/llama-b13070-bin-win-vulkan-x64.zip
- SHA-256: `7BC6F9D767629CDD1A30917BF3BCB01DE9509B59E3D13F714410F1EFF87068F7`
- License: MIT; see `LICENSE`.
- NVIDIA fallback: `llama-b13070-bin-win-cuda-12.4-x64.zip` plus the matching
  `cudart-llama-bin-win-cuda-12.4-x64.zip` runtime package. These are selected
  only when the bundled CUDA backend can enumerate a supported NVIDIA GPU.
- CUDA package SHA-256: `420B551E3D8A68235FF8D4101AA6E5B6F3DC42AFEEC9AD1B893FD5BBAC870EEF`
- CUDA runtime package SHA-256: `8C79A9B226DE4B3CACFD1F83D24F962D0773BE79F1E7B75C6AF4DED7E32AE1D6`
- Backend selection order: CUDA 12.4 for compatible NVIDIA GPUs, then Vulkan
  for compatible NVIDIA, AMD, or Intel GPUs.
- HighNet's runtime selection manifest is `MANIFEST.json`. It records the
  Windows x64 target, release/archive hashes, bundled RPC executable hash,
  CUDA compute-capability policy, and NVIDIA driver compatibility floor.
- CUDA 12.4 minor-version compatibility lists Windows driver 528.33 as a floor;
  the CUDA 12.4 release driver is 551.61. HighNet probes the actual runtime and
  also reports whether it could independently query the installed driver.
- `candidate` means that the bundled backend enumerated a device and passed
  static checks. It is not proof that every model or inference kernel works;
  `ready` is reported only after the RPC server listens successfully.

The selected RPC server is bound to `127.0.0.1:50052`. QEMU user-mode networking
uses `guestfwd` to expose it to the guest at `10.0.2.100:50052`, without
listening on the host's LAN interfaces.
