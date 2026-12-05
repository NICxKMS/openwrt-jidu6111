"""Test the actual pinned dnsmasq parser and the new lease-RPC wrapper."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class LeaseIdentityTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "Native C compiler required")
    def test_concrete_lease_identity(self):
        specified = os.environ.get("JIDU6111_DNSMASQ_SOURCE")
        if specified:
            src = Path(specified) / "src"
        else:
            sources = sorted((ROOT / "openwrt/build_dir").glob(
                "target-*/**/dnsmasq-*/src/ubus.c"))
            if not sources:
                self.skipTest("Prepared dnsmasq source required")
            if len(sources) > 1:
                self.fail("Multiple prepared dnsmasq sources; set JIDU6111_DNSMASQ_SOURCE explicitly")
            src = sources[0].parent

        util = (src / "util.c").read_text()
        parse = util[util.index("int parse_hex("):util.index("\n/* return 0 for no match")]
        ubus = (src / "ubus.c").read_text()
        start = ubus.index("static int ubus_parse_lease_hex(")
        end = ubus.index("\n}\n", start) + 3
        wrapper = ubus[start:end]
        program = r"""
#include <assert.h>
#include <ctype.h>
#include <stdlib.h>
#include <string.h>
""" + parse + wrapper + r"""
int main(void) {
  int type;
  unsigned char out[256];
  char input[] = "00:11:22:33:44:55";
  memset(out, 0xa5, sizeof(out));
  assert(ubus_parse_lease_hex(input, out, 16, &type) == 6);
  assert(!strcmp(input, "00:11:22:33:44:55"));
  assert(!memcmp(out, "\x00\x11\x22\x33\x44\x55", 6));
  assert(ubus_parse_lease_hex("00:11:*:33:44:55", out, 16, &type) == -1);
  assert(ubus_parse_lease_hex("00:11:22:33:44:55:66", out, 6, &type) == -1);
  assert(ubus_parse_lease_hex("00112233445566", out, 6, &type) == -1);
  assert(ubus_parse_lease_hex("zz", out, 16, &type) == -1);
  assert(ubus_parse_lease_hex("", out, 16, &type) == -1);
  assert(ubus_parse_lease_hex("01-00:11:22:33:44:55", out, 16, &type) == 6);
  assert(type == 1);
  char id[515];
  memset(id, 'a', 512);
  id[512] = 0;
  assert(ubus_parse_lease_hex(id, out, 256, NULL) == 256);
  id[512] = 'a'; id[513] = 'a'; id[514] = 0;
  assert(ubus_parse_lease_hex(id, out, 256, NULL) == -1);
  return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "test.c"
            binary = Path(directory) / "test"
            source.write_text(program)
            subprocess.run(["cc", "-std=c11", "-O2", str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], cwd=directory, check=True)


if __name__ == "__main__":
    unittest.main()
