"""Regression check for the prepared netifd DHCPv4 renewal hook."""
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
DHCP = "package/network/config/netifd/files/lib/netifd/dhcp.script"


class DhcpRenewTests(unittest.TestCase):
    def test_changed_lease_duration_is_reported(self):
        source = Path(os.environ.get("JIDU6111_DHCP_SCRIPT", ROOT / "openwrt" / DHCP))
        if not source.is_file():
            self.skipTest("Prepared OpenWrt sources required (make source)")
        script = source.read_text()
        # Exercise the actual hook's setup function, never the host network.
        start = script.index("setup_interface () {")
        end = script.index("\ndeconfig_interface()", start)
        mocks = r"""
proto_init_update() { :; }
proto_add_ipv4_address() { :; }
ipcalc() { return 1; }
proto_add_data() { :; }
proto_close_data() { :; }
proto_send_update() { :; }
json_add_int() { printf '%s=%s\n' "$1" "$2"; }
json_add_string() { :; }
"""
        run = "\nlease=3600 setup_interface bound\nlease=7200 setup_interface renew\n"
        result = subprocess.run(["sh", "-c", mocks + script[start:end] + run],
                                env={"PATH": os.defpath, "IFACE6RD": "0"},
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, "leasetime=3600\nleasetime=7200\n")


if __name__ == "__main__":
    unittest.main()
