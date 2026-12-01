"""Exercise the exact CE send prefix and a crash occurring during polling."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class CeRecoveryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "Native C compiler required")
    def test_crash_during_completion_poll(self):
        specified = os.environ.get("JIDU6111_ATH11K_SOURCE")
        if specified:
            path = Path(specified) / "drivers/net/wireless/ath/ath11k/ce.c"
        else:
            paths = sorted((ROOT / "openwrt/build_dir").glob(
                "target-*/**/backports-*/drivers/net/wireless/ath/ath11k/ce.c"))
            if not paths:
                self.skipTest("Prepared ath11k source required")
            path = paths[0]
        text = path.read_text()
        start = text.index("int ath11k_ce_send(")
        stop = text.index("\n\tspin_lock_bh(&ab->ce.ce_lock);\n\n\twrite_index", start)
        prefix = text[start:stop]
        program = r"""
#include <assert.h>
#include <stdint.h>
#include <errno.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
struct sk_buff { int unused; };
struct hal_srng { int unused; };
struct ring { unsigned int write_index, sw_index, nentries; };
struct ath11k_ce_pipe { struct ring *src_ring; int attr_flags; u8 pipe_num; };
struct ath11k_base {
    unsigned long dev_flags;
    struct { int ce_lock; struct ath11k_ce_pipe ce_pipe[1]; } ce;
};
#define CE_ATTR_DIS_INTR 1
#define ATH11K_CE_USAGE_THRESHOLD 4
#define ATH11K_FLAG_CRASH_FLUSH 0
static int crash_during_poll, polls;
static int test_bit(int bit, unsigned long *flags) { return (*flags >> bit) & 1; }
static void spin_lock_bh(int *lock) { ++*lock; }
static void spin_unlock_bh(int *lock) { --*lock; }
static void ath11k_ce_poll_send_completed(struct ath11k_base *ab, u8 pipe) {
    (void)pipe;
    ++polls;
    if (crash_during_poll) ab->dev_flags |= 1;
}
""" + prefix + r"""
    return 123; /* would access the source ring next */
}
int main(void) {
    struct ring ring = { 8, 0, 16 };
    struct ath11k_base ab = { .ce.ce_pipe = {{ &ring, CE_ATTR_DIS_INTR, 0 }} };
    struct sk_buff skb;
    crash_during_poll = 1;
    assert(ath11k_ce_send(&ab, &skb, 0, 0) == -ESHUTDOWN);
    assert(polls == 1 && ab.ce.ce_lock == 0);
    polls = 0;
    assert(ath11k_ce_send(&ab, &skb, 0, 0) == -ESHUTDOWN);
    assert(polls == 0); /* new pre-poll guard retained */
    ab.dev_flags = 0; crash_during_poll = 0;
    assert(ath11k_ce_send(&ab, &skb, 0, 0) == 123);
    assert(polls == 1 && ab.ce.ce_lock == 0);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "test.c"
            binary = Path(directory) / "test"
            source.write_text(program)
            subprocess.run(["cc", "-std=c11", str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], cwd=directory, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
