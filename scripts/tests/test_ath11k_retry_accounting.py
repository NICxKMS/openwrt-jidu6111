"""Exercise the downstream station retry calculation without router hardware."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / ("sources/openwrt/package/kernel/mac80211/patches/ath11k/"
                "102-wifi-ath11k-report-TX-retries-in-station-statistics.patch")


class Ath11kRetryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "Native C compiler required")
    def test_retry_calculation(self):
        patch = Path(os.environ.get("JIDU6111_RETRY_PATCH", PATCH)).read_text()
        # Compile the exact statements added to the pinned dp_rx.c function.
        hunk = patch.split("--- a/drivers/net/wireless/ath/ath11k/dp_rx.c\n", 1)[1]
        hunk = hunk.split("--- a/", 1)[0]
        statement = "\n".join(line[1:] for line in hunk.splitlines()
                              if line.startswith("+") and not line.startswith("+++"))
        program = r"""
#include <assert.h>
#include <stdint.h>
#define BIT(n) (1U << (n))
#define HTT_PPDU_STATS_TAG_USR_COMPLTN_COMMON 3
#define HTT_USR_CMPLTN_LONG_RETRY(v) ((v) & 15)
#define HTT_USR_CMPLTN_SHORT_RETRY(v) (((v) >> 4) & 15)
struct completion { uint16_t mpdu_tried, mpdu_success; uint32_t flags; };
struct user { uint32_t tlv_flags; struct completion cmpltn_cmn; };
struct sta { uint32_t tx_retries; };
static void update(struct sta *arsta, struct user *usr_stats) {
""" + statement + r"""
}
int main(void) {
    struct sta s = { .tx_retries = 7 };
    struct user u = { .tlv_flags = BIT(HTT_PPDU_STATS_TAG_USR_COMPLTN_COMMON),
                      .cmpltn_cmn = { 128, 64, 0xff } };
    update(&s, &u);
    assert(s.tx_retries == 71); /* aggregate retries can exceed 30 */
    u.cmpltn_cmn.mpdu_success = 128;
    update(&s, &u);
    assert(s.tx_retries == 71); /* all successful */
    u.cmpltn_cmn.mpdu_success = 129;
    update(&s, &u);
    assert(s.tx_retries == 71); /* malformed completion: no underflow */
    u.tlv_flags = 0;
    u.cmpltn_cmn.mpdu_success = 0;
    update(&s, &u);
    assert(s.tx_retries == 71); /* missing completion TLV */
    u.tlv_flags = BIT(HTT_PPDU_STATS_TAG_USR_COMPLTN_COMMON);
    u.cmpltn_cmn.mpdu_tried = 2;
    u.cmpltn_cmn.mpdu_success = 1;
    update(&s, &u);
    assert(s.tx_retries == 72); /* accumulate subsequent completion */
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "retry.c"
            binary = Path(tmp) / "retry"
            source.write_text(program)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], cwd=tmp, check=True,
                           capture_output=True)


if __name__ == "__main__":
    unittest.main()
