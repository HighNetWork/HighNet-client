import unittest
from unittest.mock import patch

import start_vm


class QemuHeadlessTests(unittest.TestCase):
    @patch("start_vm.subprocess.run")
    def test_shell_commands_do_not_open_console_windows(self, run):
        start_vm.run("powershell -NoProfile -Command Get-Date", capture=True)
        start_vm.run("netsh interface show interface", capture=False)

        expected_flags = getattr(start_vm.subprocess, "CREATE_NO_WINDOW", 0)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(
            all(call.kwargs.get("creationflags") == expected_flags for call in run.call_args_list)
        )

    @patch("start_vm.subprocess.Popen")
    def test_qemu_process_does_not_open_console_window(self, popen):
        start_vm._start_qemu_process(["qemu-system-x86_64"], cwd=r"C:\HighNet\qemu")

        self.assertEqual(
            popen.call_args.kwargs["creationflags"],
            getattr(start_vm.subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertIs(popen.call_args.kwargs["stderr"], start_vm.subprocess.PIPE)

    def test_qemu_command_disables_graphics_and_does_not_enable_vnc(self):
        command = start_vm._build_qemu_cmd(
            r"C:\HighNet\qemu\qemu-system-x86_64.exe",
            r"C:\HighNet\data\compute.qcow2",
            ["-netdev", "user,id=net0"],
            ["-display", "none", "-monitor", "tcp:127.0.0.1:50000,server,nowait"],
        )

        self.assertIn("-display", command)
        self.assertEqual(command[command.index("-display") + 1], "none")
        self.assertIn("-L", command)
        self.assertEqual(command[command.index("-L") + 1], r"C:\HighNet\qemu\share")
        self.assertNotIn("-vnc", command)
        self.assertNotIn("vnc", " ".join(command).lower())


if __name__ == "__main__":
    unittest.main()
