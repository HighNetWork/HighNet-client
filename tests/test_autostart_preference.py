import json
from pathlib import Path
from types import SimpleNamespace

import gui_server


def test_enabled_autostart_preference_repairs_a_missing_task(tmp_path, monkeypatch):
    pref = tmp_path / ".highnet_autostart.json"
    pref.write_text(json.dumps({"enabled": True}), encoding="utf-8")
    calls = []

    monkeypatch.setattr(gui_server, "_autostart_preference_path", lambda: str(pref))
    monkeypatch.setattr(gui_server, "_is_autostart_task_registered", lambda: False)
    monkeypatch.setattr(gui_server, "_autostart_task_uses_legacy_batch", lambda: False)
    monkeypatch.setattr(gui_server, "_set_autostart_enabled", lambda enabled: (calls.append(enabled) or True, None))
    monkeypatch.setattr(gui_server, "_run_autostart_task", lambda: calls.append("run"))

    gui_server._repair_autostart_task()

    assert calls == [True, "run"]


def test_existing_task_migrates_to_saved_enabled_preference(tmp_path, monkeypatch):
    pref = tmp_path / ".highnet_autostart.json"
    monkeypatch.setattr(gui_server, "_autostart_preference_path", lambda: str(pref))
    monkeypatch.setattr(gui_server, "_is_autostart_task_registered", lambda: True)
    monkeypatch.setattr(gui_server, "_autostart_task_uses_legacy_batch", lambda: False)

    gui_server._repair_autostart_task()

    assert json.loads(pref.read_text(encoding="utf-8")) == {"enabled": True}


def test_autostart_task_uses_windowless_launcher_for_frozen_tui(tmp_path, monkeypatch):
    commands = []
    runtime = tmp_path / "runtime-tui-session"
    runtime.mkdir()
    wrapper = runtime / "HighNetAutostart.exe"
    wrapper.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(gui_server.sys, "platform", "win32")
    monkeypatch.setattr(gui_server.sys, "frozen", True, raising=False)
    monkeypatch.setattr(gui_server.sys, "executable", str(runtime / "start_vm.exe"))
    monkeypatch.setattr(gui_server, "get_runtime_dir", lambda: str(tmp_path))
    monkeypatch.setattr(gui_server, "_save_autostart_preference", lambda enabled: None)

    def fake_run(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(gui_server.subprocess, "run", fake_run)

    assert gui_server._set_autostart_enabled(True) == (True, None)
    task_command = commands[0][commands[0].index("/tr") + 1]
    installed = Path(gui_server._stable_autostart_launcher(str(wrapper)))
    assert str(installed) in task_command
    assert installed.read_bytes() == wrapper.read_bytes()
    assert "--no-gui" not in task_command
    assert "highnetwork_autostart.bat" not in task_command
    assert not (tmp_path / "highnetwork_autostart.bat").exists()


def test_identical_running_launcher_is_not_replaced(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime-tui-session"
    runtime.mkdir()
    source = runtime / "HighNetAutostart.exe"
    source.write_bytes(b"same launcher image")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(gui_server.sys, "frozen", True, raising=False)
    monkeypatch.setattr(gui_server.sys, "executable", str(runtime / "start_vm.exe"))
    target = Path(gui_server._stable_autostart_launcher(str(source)))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    monkeypatch.setattr(
        gui_server.shutil,
        "copy2",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("identical launcher should not be copied")),
    )

    assert gui_server._install_stable_autostart_launcher() == str(target)


def test_old_tui_console_task_is_detected_for_windowless_migration(tmp_path, monkeypatch):
    old_runtime = tmp_path / "runtime-tui"
    current_runtime = tmp_path / "runtime-tui-session"
    old_runtime.mkdir()
    current_runtime.mkdir()
    (current_runtime / "HighNetAutostart.exe").touch()
    monkeypatch.setattr(gui_server.sys, "executable", str(current_runtime / "start_vm.exe"))
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
    <Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
      <Actions><Exec><Command>{old_runtime / 'start_vm.exe'}</Command><Arguments>--no-gui</Arguments></Exec></Actions>
    </Task>""".encode("utf-16")
    monkeypatch.setattr(
        gui_server.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=xml, stderr=b""),
    )

    assert gui_server._autostart_task_uses_legacy_batch() is True


def test_session_launcher_task_is_migrated_to_stable_path(tmp_path, monkeypatch):
    stable = tmp_path / "HighNet" / "runtime-tui" / "HighNetAutostart-current.exe"
    session = tmp_path / "HighNet" / "runtime-tui-session-new" / "HighNetAutostart.exe"
    stable.parent.mkdir(parents=True)
    session.parent.mkdir(parents=True)
    stable.touch()
    session.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
    <Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
      <Actions><Exec><Command>{session}</Command></Exec></Actions>
    </Task>""".encode("utf-16")
    monkeypatch.setattr(
        gui_server.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=xml, stderr=b""),
    )

    assert gui_server._autostart_task_uses_legacy_batch() is True
