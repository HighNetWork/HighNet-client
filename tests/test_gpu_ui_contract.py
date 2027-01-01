from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_config_ui_blocks_gpu_enable_without_candidate_and_renders_reasons():
    source = (PROJECT_ROOT / "frontend" / "src" / "pages" / "ConfigScreen.tsx").read_text(encoding="utf-8")
    assert "!config.linux && <Card" not in source, "GPU sharing controls must remain available in the Linux GUI"
    assert "if (enabled && !compatibility?.can_start)" in source
    assert "if (gpuSharing && !config.gpu_compatibility?.can_start)" in source
    assert "config.gpu_compatibility.can_start" in source
    assert "backend.reason" in source
    assert "backend.excluded_devices" in source
    assert "sub.state" in source
    assert "Предварительная проверка; готовность подтверждается запуском backend." in source


def test_status_ui_renders_runtime_per_backend_state_and_failures():
    source = (PROJECT_ROOT / "frontend" / "src" / "pages" / "StatusScreen.tsx").read_text(encoding="utf-8")
    assert "setGpuServices(status.gpu_services ?? {})" in source
    assert "Object.entries(gpuServices)" in source
    assert "service.state" in source
    assert "service.devices" in source
    assert "service.excluded_devices" in source
    assert "service.error" in source
    assert "service.alternatives" in source
    assert "deviceStatus?.reason === 'auth_required'" in source
    assert "Проверьте API-ключ гостевого сервиса." in source


def test_guest_status_authorization_hint_is_localized_for_every_gui_language():
    source = (PROJECT_ROOT / "frontend" / "src" / "i18n.tsx").read_text(encoding="utf-8")
    key = "VM ответила, но отклонила запрос статуса (401/403). Проверьте API-ключ гостевого сервиса."
    assert source.count(key) == 5
