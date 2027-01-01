#!/usr/bin/env python3
"""Small CUDA Driver API vector-add test for the LUPINE Linux client shim."""

import ctypes
import math
import sys


def fail(message: str, code: int = 1) -> None:
    print(message, file=sys.stderr, flush=True)
    raise SystemExit(code)


try:
    cuda = ctypes.CDLL("libcuda.so.1")
except OSError as exc:
    fail(f"Cannot load LUPINE CUDA client libcuda.so.1: {exc}")

cuda.cuInit.argtypes = [ctypes.c_uint]
cuda.cuInit.restype = ctypes.c_int
result = cuda.cuInit(0)
if result:
    fail(f"cuInit failed: CUDA error {result}")

count = ctypes.c_int()
cuda.cuDeviceGetCount.argtypes = [ctypes.POINTER(ctypes.c_int)]
cuda.cuDeviceGetCount.restype = ctypes.c_int
result = cuda.cuDeviceGetCount(ctypes.byref(count))
if result or count.value < 1:
    fail(f"No remote CUDA device available (error {result}, count {count.value})")

device = ctypes.c_int()
cuda.cuDeviceGet.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_int]
cuda.cuDeviceGet.restype = ctypes.c_int
result = cuda.cuDeviceGet(ctypes.byref(device), 0)
if result:
    fail(f"cuDeviceGet failed: CUDA error {result}")

name = ctypes.create_string_buffer(256)
cuda.cuDeviceGetName.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
cuda.cuDeviceGetName.restype = ctypes.c_int
result = cuda.cuDeviceGetName(name, len(name), device.value)
if result:
    fail(f"cuDeviceGetName failed: CUDA error {result}")
print(f"CUDA device: {name.value.decode('utf-8', errors='replace')}", flush=True)

context = ctypes.c_void_p()
cuda.cuCtxCreate_v2.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint, ctypes.c_int]
cuda.cuCtxCreate_v2.restype = ctypes.c_int
result = cuda.cuCtxCreate_v2(ctypes.byref(context), 0, device.value)
if result:
    fail(f"cuCtxCreate_v2 failed: CUDA error {result}")

ptx = br"""
.version 6.0
.target sm_30
.address_size 64
.visible .entry vector_add(
    .param .u64 a_ptr,
    .param .u64 b_ptr,
    .param .u64 c_ptr,
    .param .u32 count
)
{
    .reg .pred %p<2>;
    .reg .b32 %r<5>;
    .reg .b64 %rd<8>;
    .reg .f32 %f<4>;
    ld.param.u64 %rd1, [a_ptr];
    ld.param.u64 %rd2, [b_ptr];
    ld.param.u64 %rd3, [c_ptr];
    ld.param.u32 %r1, [count];
    mov.u32 %r2, %ctaid.x;
    mov.u32 %r3, %ntid.x;
    mov.u32 %r4, %tid.x;
    mad.lo.u32 %r2, %r2, %r3, %r4;
    setp.ge.u32 %p1, %r2, %r1;
    @%p1 bra DONE;
    mul.wide.u32 %rd4, %r2, 4;
    add.s64 %rd5, %rd1, %rd4;
    add.s64 %rd6, %rd2, %rd4;
    add.s64 %rd7, %rd3, %rd4;
    ld.global.f32 %f1, [%rd5];
    ld.global.f32 %f2, [%rd6];
    add.f32 %f3, %f1, %f2;
    st.global.f32 [%rd7], %f3;
DONE:
    ret;
}
"""

module = ctypes.c_void_p()
cuda.cuModuleLoadData.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
cuda.cuModuleLoadData.restype = ctypes.c_int
ptx_buffer = ctypes.create_string_buffer(ptx)
result = cuda.cuModuleLoadData(ctypes.byref(module), ctypes.cast(ptx_buffer, ctypes.c_void_p))
if result:
    fail(f"cuModuleLoadData failed: CUDA error {result}")

function = ctypes.c_void_p()
cuda.cuModuleGetFunction.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_char_p]
cuda.cuModuleGetFunction.restype = ctypes.c_int
result = cuda.cuModuleGetFunction(ctypes.byref(function), module, b"vector_add")
if result:
    fail(f"cuModuleGetFunction failed: CUDA error {result}")

count_values = 256
values_a = [float(i) for i in range(count_values)]
values_b = [float(2 * i) for i in range(count_values)]
host_a = (ctypes.c_float * count_values)(*values_a)
host_b = (ctypes.c_float * count_values)(*values_b)
host_c = (ctypes.c_float * count_values)()
size = ctypes.sizeof(host_a)
device_a = ctypes.c_uint64()
device_b = ctypes.c_uint64()
device_c = ctypes.c_uint64()

cuda.cuMemAlloc_v2.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t]
cuda.cuMemAlloc_v2.restype = ctypes.c_int
for pointer in (device_a, device_b, device_c):
    result = cuda.cuMemAlloc_v2(ctypes.byref(pointer), size)
    if result:
        fail(f"cuMemAlloc_v2 failed: CUDA error {result}")

cuda.cuMemcpyHtoD_v2.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
cuda.cuMemcpyHtoD_v2.restype = ctypes.c_int
for pointer, host in ((device_a, host_a), (device_b, host_b)):
    result = cuda.cuMemcpyHtoD_v2(pointer.value, ctypes.cast(host, ctypes.c_void_p), size)
    if result:
        fail(f"cuMemcpyHtoD_v2 failed: CUDA error {result}")

arguments = [ctypes.c_uint64(device_a.value), ctypes.c_uint64(device_b.value),
             ctypes.c_uint64(device_c.value), ctypes.c_uint32(count_values)]
kernel_args = (ctypes.c_void_p * len(arguments))(
    *(ctypes.addressof(argument) for argument in arguments)
)
cuda.cuLaunchKernel.argtypes = [
    ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
]
cuda.cuLaunchKernel.restype = ctypes.c_int
result = cuda.cuLaunchKernel(
    function, math.ceil(count_values / 128), 1, 1, 128, 1, 1, 0, None, kernel_args, None
)
if result:
    fail(f"cuLaunchKernel failed: CUDA error {result}")

cuda.cuCtxSynchronize.restype = ctypes.c_int
result = cuda.cuCtxSynchronize()
if result:
    fail(f"cuCtxSynchronize failed: CUDA error {result}")
cuda.cuMemcpyDtoH_v2.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_size_t]
cuda.cuMemcpyDtoH_v2.restype = ctypes.c_int
result = cuda.cuMemcpyDtoH_v2(ctypes.cast(host_c, ctypes.c_void_p), device_c.value, size)
if result:
    fail(f"cuMemcpyDtoH_v2 failed: CUDA error {result}")

if not all(host_c[i] == values_a[i] + values_b[i] for i in range(count_values)):
    fail("vector_add produced incorrect output")
print(f"vector_add: PASS ({count_values} elements; last={host_c[-1]})", flush=True)

for pointer in (device_a, device_b, device_c):
    cuda.cuMemFree_v2.argtypes = [ctypes.c_uint64]
    cuda.cuMemFree_v2.restype = ctypes.c_int
    result = cuda.cuMemFree_v2(pointer.value)
    if result:
        fail(f"cuMemFree_v2 failed: CUDA error {result}")
cuda.cuModuleUnload.argtypes = [ctypes.c_void_p]
cuda.cuModuleUnload.restype = ctypes.c_int
cuda.cuModuleUnload(module)
cuda.cuCtxDestroy_v2.argtypes = [ctypes.c_void_p]
cuda.cuCtxDestroy_v2.restype = ctypes.c_int
result = cuda.cuCtxDestroy_v2(context)
if result:
    fail(f"cuCtxDestroy_v2 failed: CUDA error {result}")
