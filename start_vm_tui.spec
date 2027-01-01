# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_all
import os

flask_datas, flask_binaries, flask_hiddenimports = collect_all('flask')
crypto_datas, crypto_binaries, crypto_hiddenimports = collect_all('cryptography')
tui_runtime = os.path.abspath(os.environ.get('HIGHNET_TUI_RUNTIME', ''))
if not tui_runtime or not os.path.isfile(tui_runtime):
    raise RuntimeError(f'OpenTUI runtime not found: {tui_runtime}')
tui_notices = os.path.abspath(os.path.join('tui', 'THIRD_PARTY_NOTICES.md'))
if not os.path.isfile(tui_notices):
    raise RuntimeError(f'OpenTUI third-party notices not found: {tui_notices}')

app_icon = os.path.join(os.path.dirname(SPEC), 'packaging', 'assets', 'highnet.ico')
if not os.path.isfile(app_icon):
    raise RuntimeError(f'Application icon not found: {app_icon}')

a = Analysis(
    ['start_vm.py'],
    pathex=[],
    binaries=flask_binaries + crypto_binaries,
    datas=[
        ('qemu', 'qemu'),
        ('llama-runtime', 'llama-runtime'),
        ('lupine-runtime', 'lupine-runtime'),
        ('rpc_adapter.py', 'guest-tools'),
        ('rpc_client_proxy.py', 'guest-tools'),
        ('guest-tools/install-lupine-client.sh', 'guest-tools'),
        ('guest-tools/lupine_cuda_smoke.py', 'guest-tools'),
        ('guest-tools/lupine-client-pr615-cuda-11.8.0-ubuntu24.04-x86_64.zip', 'guest-tools'),
        (tui_runtime, 'tui'),
        (tui_notices, 'tui'),
    ] + flask_datas + crypto_datas,
    hiddenimports=flask_hiddenimports + crypto_hiddenimports + ['rpc_supervisor', 'lupine_rpc'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['webview'],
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
    console=True,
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
