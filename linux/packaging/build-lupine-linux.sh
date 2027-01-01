#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Linux LUPINE runtime build must run in a Linux environment." >&2
  exit 1
fi
if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "Linux LUPINE runtime currently supports x86_64 only." >&2
  exit 1
fi

src_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source_dir="${1:?usage: build-lupine-linux.sh <lupine-source-dir> <cuda-toolkit-root> [build-dir]}"
cuda_root="${2:?usage: build-lupine-linux.sh <lupine-source-dir> <cuda-toolkit-root> [build-dir]}"
build_dir="${3:-$src_root/linux/build/lupine-linux}"

command -v cmake >/dev/null || { echo "cmake is required" >&2; exit 1; }
command -v ninja >/dev/null || { echo "ninja is required" >&2; exit 1; }
command -v gcc-11 >/dev/null || { echo "gcc-11 is required by CUDA 11.8" >&2; exit 1; }
command -v g++-11 >/dev/null || { echo "g++-11 is required by CUDA 11.8" >&2; exit 1; }

python3 "$src_root/linux/packaging/patch-lupine-linux-bind.py" "$source_dir"
cmake -S "$source_dir" -B "$build_dir" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER="$(command -v gcc-11)" \
  -DCMAKE_CXX_COMPILER="$(command -v g++-11)" \
  -DCMAKE_CUDA_HOST_COMPILER="$(command -v g++-11)" \
  -DCMAKE_CUDA_FLAGS="-ccbin=$(command -v g++-11)" \
  -DCUDAToolkit_ROOT="$cuda_root" \
  -DCMAKE_CUDA_COMPILER="$cuda_root/bin/nvcc" \
  '-DCMAKE_CUDA_ARCHITECTURES=52;61;75;86' \
  -DLUPINE_BUILD_CUDA=ON -DLUPINE_BUILD_NVML=ON \
  -DLUPINE_BUILD_HIP=OFF -DLUPINE_BUILD_SERVER=ON -DBUILD_TESTING=OFF
cmake --build "$build_dir" --target lupine_driver_server --parallel "${JOBS:-4}"
install -D -m 0755 "$build_dir/lupine_driver_server" "$src_root/linux/packaging/assets/lupine_driver_server"
install -D -m 0644 "$source_dir/LICENSE" "$src_root/linux/packaging/assets/LUPINE-LICENSE"
echo "Built and staged Linux LUPINE server at $src_root/linux/packaging/assets/lupine_driver_server"
