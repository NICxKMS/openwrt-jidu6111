"""Check the prepared ath11k sizing helpers and all coupled TX allocations."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class LowMemoryRingTests(unittest.TestCase):
    def prepared_source(self):
        specified = os.environ.get("JIDU6111_ATH11K_SOURCE")
        if specified:
            return Path(specified) / "drivers/net/wireless/ath/ath11k"
        paths = sorted((ROOT / "openwrt/build_dir").glob(
            "target-*/**/backports-*/drivers/net/wireless/ath/ath11k/core.h"))
        if not paths:
            self.skipTest("Prepared ath11k source required")
        return paths[0].parent

    @unittest.skipUnless(shutil.which("cc"), "Native C compiler required")
    def test_memory_modes_and_completion_fifo_wrap(self):
        src = self.prepared_source()
        core = (src / "core.h").read_text()
        dp = (src / "dp.h").read_text()
        helpers = core[core.index("static inline bool ath11k_dp_low_memory("):
                       core.index("#endif /* _CORE_H_ */")]
        constants = "\n".join(re.search(
            r"^#define " + name + r"\s+\d+$", dp, re.M).group()
            for name in ("DP_TX_COMP_RING_SIZE", "DP_REO_DST_RING_SIZE",
                         "DP_RXDMA_BUF_RING_SIZE"))
        wrap = re.search(r"^#define ATH11K_TX_COMPL_NEXT.*$", dp, re.M).group()
        program = r"""
#include <stdbool.h>
#include <stdint.h>
#include <assert.h>
typedef uint32_t u32;
enum { ATH11K_HW_IPQ9574, ATH11K_HW_QCN9074_HW10, OTHER };
struct ath11k_base {
    struct { int fw_mem_mode; } hw_params;
    int hw_rev;
};
""" + constants + "\n" + wrap + "\n" + helpers + r"""
int main(void)
{
    for (int radio = 0; radio < 3; radio++)
        for (int mode = 0; mode < 3; mode++) {
            struct ath11k_base a = { {mode}, radio };
            bool low = mode > 0 && radio != OTHER;
            u32 size = ath11k_dp_tx_comp_ring_size(&a);
            assert(size == (low ? 8192 : 32768));
            assert(ath11k_dp_reo_dst_ring_size(&a) == (low ? 1024 : 2048));
            assert(ath11k_dp_rxdma_buf_ring_size(&a) ==
                   (low && radio == ATH11K_HW_IPQ9574 ? 1024 : 2048));
            u32 head = 0, tail = size - 1, count = 0;
            while (ATH11K_TX_COMPL_NEXT(&a, head) != tail) {
                head = ATH11K_TX_COMPL_NEXT(&a, head);
                assert(head < size);
                count++;
            }
            assert(count == size - 2);
            count = 0;
            while (ATH11K_TX_COMPL_NEXT(&a, tail) != head) {
                tail = ATH11K_TX_COMPL_NEXT(&a, tail);
                assert(tail < size);
                count++;
            }
            assert(count == size - 2);
            assert(ATH11K_TX_COMPL_NEXT(&a, size - 1) == 0);
        }
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            test = Path(directory) / "test.c"
            binary = Path(directory) / "test"
            test.write_text(program)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(test), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_allocation_and_indexing_share_size(self):
        src = self.prepared_source()
        for name in ("dp.c", "dp_rx.c", "dp_tx.c"):
            text = (src / name).read_text()
            self.assertNotRegex(text, r"\b(?:DP_TX_COMP_RING_SIZE|DP_TX_IDR_SIZE|DP_REO_DST_RING_SIZE|DP_RXDMA_BUF_RING_SIZE)\b")
        dp = (src / "dp.c").read_text()
        self.assertEqual(dp.count("ath11k_dp_tx_comp_ring_size(ab)"), 3)
        tx = (src / "dp_tx.c").read_text()
        self.assertEqual(tx.count("ATH11K_TX_COMPL_NEXT(ab,"), 5)
        self.assertIn("ath11k_dp_tx_comp_ring_size(ab) - 1, GFP_ATOMIC", tx)
        rx = (src / "dp_rx.c").read_text()
        self.assertIn("ath11k_dp_reo_dst_ring_size(ab)", rx)
        self.assertIn("ath11k_dp_rxdma_buf_ring_size(ab)", rx)


if __name__ == "__main__":
    unittest.main()
