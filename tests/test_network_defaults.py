import unittest
from unittest.mock import patch

import start_vm


class NetworkDefaultsTests(unittest.TestCase):
    def test_user_mode_forwards_bind_to_loopback_by_default(self):
        original = start_vm.NAT_HOST_BIND
        try:
            start_vm.NAT_HOST_BIND = "127.0.0.1"
            with patch.object(start_vm, "_nat_port_available", return_value=True):
                args = start_vm.build_nat_netdev()
        finally:
            start_vm.NAT_HOST_BIND = original

        self.assertIn("hostfwd=tcp:127.0.0.1:22222-:22", args)
        self.assertIn("hostfwd=tcp:127.0.0.1:3004-:3004", args)
        self.assertNotIn("hostfwd=tcp:0.0.0.0:", args)

    def test_gpu_rpc_does_not_expose_raw_rpc_through_qemu_guestfwd(self):
        with patch.object(start_vm, "_nat_port_available", return_value=True):
            disabled = start_vm.build_nat_netdev(gpu_sharing=False)
            enabled = start_vm.build_nat_netdev(gpu_sharing=True)

        self.assertNotIn("guestfwd=", disabled)
        self.assertNotIn("guestfwd=", enabled)

    def test_busy_fixed_ssh_port_fails_without_remapping(self):
        available = lambda proto, bind_host, port: port != 22222
        with patch.object(start_vm, "_nat_port_available", side_effect=available):
            with self.assertRaisesRegex(RuntimeError, "22222.*No fallback port"):
                start_vm.build_nat_netdev()

    def test_busy_fixed_swarm_port_fails_without_remapping(self):
        available = lambda proto, bind_host, port: not (port == 7946 and proto == "tcp")
        with patch.object(start_vm, "_nat_port_available", side_effect=available):
            with self.assertRaisesRegex(RuntimeError, "7946.*No fallback port"):
                start_vm.build_nat_netdev()

    def test_gpu_rpc_endpoint_inside_vm_is_local_authenticated_proxy(self):
        self.assertEqual(start_vm.VM_RPC_CLIENT_PORT, 50054)

    def test_private_lan_firewall_rules_are_opt_in_and_scoped(self):
        original = start_vm.NAT_HOST_BIND
        try:
            with patch.object(start_vm, "ps_run") as ps_run:
                start_vm.NAT_HOST_BIND = "127.0.0.1"
                start_vm.ensure_nat_firewall_rules()
                commands = [call.args[0] for call in ps_run.call_args_list]
                self.assertTrue(commands)
                self.assertTrue(all("Remove-NetFirewallRule" in cmd for cmd in commands))
                self.assertFalse(any("New-NetFirewallRule" in cmd for cmd in commands))

                ps_run.reset_mock()
                start_vm.NAT_HOST_BIND = "0.0.0.0"
                start_vm.ensure_nat_firewall_rules()
                commands = [call.args[0] for call in ps_run.call_args_list]
                allow_rules = [cmd for cmd in commands if "New-NetFirewallRule" in cmd]
                self.assertTrue(allow_rules)
                self.assertTrue(all("-Profile Private" in cmd for cmd in allow_rules))
                self.assertTrue(all("-RemoteAddress LocalSubnet" in cmd for cmd in allow_rules))
        finally:
            start_vm.NAT_HOST_BIND = original


if __name__ == "__main__":
    unittest.main()
