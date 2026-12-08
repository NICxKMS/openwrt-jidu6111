"""Exercise the prepared ubus channel-definition block against hostapd's real helpers."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ChannelSwitchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "Native C compiler required")
    def test_channel_centers_and_validation(self):
        specified = os.environ.get("JIDU6111_HOSTAPD_SOURCE")
        if specified:
            source = Path(specified)
        else:
            paths = sorted((ROOT / "openwrt/build_dir").glob(
                "target-*/**/hostapd-*/src/ap/ubus.c"))
            if not paths:
                self.skipTest("Prepared hostapd source required")
            source = paths[0].parents[2]
        text = (source / "src/ap/ubus.c").read_text()
        start = text.index("\tswitch (css.freq_params.bandwidth)", text.index("hostapd_switch_chan("))
        end = text.index("\n\tfor (i = 0; i < hapd->iface->num_bss", start)
        block = text[start:end]
        program = r"""
#include "utils/includes.h"
#include "utils/common.h"
#include "drivers/driver.h"
#include "common/ieee802_11_defs.h"
#include "common/ieee802_11_common.h"
#include "common/hw_features_common.h"
#include <assert.h>
#define UBUS_STATUS_INVALID_ARGUMENT 2
#define hostapd_get_punct_bitmap(hapd, ...) 0
static int validate(struct hostapd_freq_params *p) {
    struct csa_settings css = {.freq_params = *p};
    struct hostapd_channel_info info;
    struct { int hw_mode, enable_edmg; u8 edmg_channel; u32 vht_capab; } conf =
        {HOSTAPD_MODE_IEEE80211A, 0, 0, 0};
    typeof(conf) *iconf = &conf;
    struct hostapd_hw_modes hw = {.vht_capab = VHT_CAP_SUPP_CHAN_WIDTH_160MHZ};
    struct hostapd_hw_modes *mode = &hw;
    u8 seg0 = 0, seg1 = 0, chwidth;
    u32 vht_capab;
""" + block + r"""
    *p = css.freq_params;
    return 0;
}
int main(void) {
    struct hostapd_freq_params p = {
        .freq=5180, .channel=36, .bandwidth=160, .center_freq1=5250,
        .sec_channel_offset=1, .ht_enabled=1, .vht_enabled=1
    };
    assert(validate(&p)==0 && p.bandwidth==160 && p.center_freq1==5250);
    p.center_freq1=0;
    assert(validate(&p)==UBUS_STATUS_INVALID_ARGUMENT);
    p.center_freq1=1234;
    assert(validate(&p)==UBUS_STATUS_INVALID_ARGUMENT);
    p.center_freq1=5210; p.bandwidth=80;
    assert(validate(&p)==0 && p.center_freq1==5210 && p.bandwidth==80);
    p.center_freq1=0;
    assert(validate(&p)==0 && p.center_freq1==5210 && p.bandwidth==80);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            test = Path(directory) / "test.c"
            binary = Path(directory) / "test"
            test.write_text(program)
            subprocess.run([
                "cc", "-std=gnu11", "-ffunction-sections", "-fdata-sections",
                "-DCONFIG_NO_STDOUT_DEBUG",
                *[f"-I{source / name}" for name in ("src", "src/utils", "src/common")],
                str(test), str(source / "src/common/hw_features_common.c"),
                str(source / "src/common/ieee802_11_common.c"),
                "-Wl,--gc-sections", "-o", str(binary),
            ], check=True)
            subprocess.run([str(binary)], cwd=directory, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
