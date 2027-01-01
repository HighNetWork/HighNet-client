import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_llama_runtime_manifest_records_pinned_windows_gpu_bundles():
    manifest = json.loads((PROJECT_ROOT / "llama-runtime" / "MANIFEST.json").read_text(encoding="utf-8"))
    upstream = (PROJECT_ROOT / "llama-runtime" / "UPSTREAM.md").read_text(encoding="utf-8").lower()
    assert manifest["host"] == {"os": "windows", "architecture": "x86_64"}
    assert manifest["release"] == "b13070"
    assert len(manifest["server_executable"]["sha256"]) == 64

    cuda = manifest["backends"]["cuda"]
    assert cuda["toolkit"] == "12.4"
    assert cuda["gpu_vendor"] == "NVIDIA"
    assert cuda["compute_capability"] == {"min": 5.0, "max": 9.0}
    assert cuda["windows_driver_min_minor_compat"]
    assert cuda["windows_driver_recommended"]
    assert len(cuda["archive_sha256"]) == 64
    assert len(cuda["runtime_archive_sha256"]) == 64
    assert cuda["archive_sha256"] in upstream
    assert cuda["runtime_archive_sha256"] in upstream

    vulkan = manifest["backends"]["vulkan"]
    assert vulkan["gpu_vendor"] == "NVIDIA, AMD, Intel"
    assert len(vulkan["archive_sha256"]) == 64
    assert vulkan["archive_sha256"] in upstream


def test_compatibility_docs_separate_detected_from_hardware_validated():
    docs = (PROJECT_ROOT / "docs" / "platform-compatibility.md").read_text(encoding="utf-8")
    upstream = (PROJECT_ROOT / "llama-runtime" / "UPSTREAM.md").read_text(encoding="utf-8")

    for required in (
        "Windows 11 x64",
        "Windows 7 / 8 / 8.1",
        "AMD and Intel physical adapters have not been tested",
        "candidate",
        "not a model inference test",
        "Linux guest",
        "ARM64 guest is unsupported",
    ):
        assert required in docs
    assert "MANIFEST.json" in upstream
    assert "528.33" in upstream
