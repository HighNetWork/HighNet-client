# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_all
import os

webview_datas, webview_binaries, webview_hiddenimports = collect_all('webview')
crypto_datas, crypto_binaries, crypto_hiddenimports = collect_all('cryptography')
frontend_dist = os.path.abspath(
    os.environ.get('HIGHNET_FRONTEND_DIST', os.path.join('frontend', 'dist'))
)
if not os.path.isfile(os.path.join(frontend_dist, 'index.html')):
    raise RuntimeError(f'Frontend build not found: {frontend_dist}')

app_icon = os.path.join(os.path.dirname(SPEC), 'packaging', 'assets', 'highnet.ico')
if not os.path.isfile(app_icon):
    raise RuntimeError(f'Application icon not found: {app_icon}')
tui_runtime = os.environ.get('HIGHNET_TUI_RUNTIME', '').strip()
if tui_runtime and not os.path.isfile(tui_runtime):
    raise RuntimeError(f'OpenTUI runtime not found: {tui_runtime}')
tui_datas = [(tui_runtime, 'tui')] if tui_runtime else []

a = Analysis(
    ['start_vm.py'],
    pathex=[],
    binaries=webview_binaries + crypto_binaries,
    datas=[
        ('qemu', 'qemu'),
        ('llama-runtime', 'llama-runtime'),
        ('lupine-runtime', 'lupine-runtime'),
        (frontend_dist, 'frontend/dist'),
        ('rpc_adapter.py', 'guest-tools'),
        ('rpc_client_proxy.py', 'guest-tools'),
        ('guest-tools/install-lupine-client.sh', 'guest-tools'),
        ('guest-tools/lupine_cuda_smoke.py', 'guest-tools'),
        ('guest-tools/lupine-client-pr615-cuda-11.8.0-ubuntu24.04-x86_64.zip', 'guest-tools'),
    ] + tui_datas + webview_datas + crypto_datas,
    hiddenimports=webview_hiddenimports + crypto_hiddenimports + ['rpc_supervisor', 'lupine_rpc'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='start_vm',
    icon=app_icon,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=['ggml-cuda.dll', 'ggml-vulkan.dll'],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=['ggml-cuda.dll', 'ggml-vulkan.dll'],
    name='start_vm',
)
