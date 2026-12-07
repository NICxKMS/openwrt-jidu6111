"""Regression coverage for the pinned fping line-framing repair."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / "sources/supplements/cake-autorate/patches/100-atomic-fping-and-validate-samples.patch"


class CakeAutorateFraming(unittest.TestCase):
    def test_pinned_patch_has_atomic_relay_and_defensive_parser(self):
        data = PATCH.read_text()
        self.assertIn("while IFS= read -r fping_line; do", data)
        self.assertIn("printf '%s\\n' ", data)
        self.assertIn("SARS rate samples", data)
        self.assertIn("command[6]}", data)
        self.assertIn("last_timestamp_reflectors_us", data)
        self.assertIn("command[1]} =~ ^(0|[1-9][0-9]{0,8})$", data)

    def test_fragmented_pinger_and_rate_writer_remain_separate(self):
        # Deliberately split every synthetic fping response into two writes
        # while concurrent SARS updates write to the same main pipe.
        script = r"""
set -euo pipefail
exec {main_fd}<> <(:)
(
  for ((i=1; i<=80; i++)); do
    printf 'FPING-%d-part-' "$i"
    sleep 0.001
    printf 'end-%d\n' "$i"
  done
) > >(
  while IFS= read -r fping_line; do
    printf '%s\n' "$fping_line" >&"$main_fd"
  done
) &
ping_pid=$!
(
  for ((i=1; i<=80; i++)); do
    printf 'SARS %d %d\n' "$i" "$i" >&"$main_fd"
  done
) &
rate_pid=$!
for ((i=0; i<160; i++)); do
  IFS= read -r -t 3 -u "$main_fd" line || exit 51
  printf '%s\n' "$line"
done
wait "$ping_pid" "$rate_pid"
"""
        result = subprocess.run(
            ["bash", "-c", script], capture_output=True, text=True, timeout=15,
            check=True,
        )
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 160)
        self.assertEqual(
            {line for line in lines if line.startswith("FPING-")},
            {f"FPING-{i}-part-end-{i}" for i in range(1, 81)},
        )
        self.assertEqual(
            {line for line in lines if line.startswith("SARS ")},
            {f"SARS {i} {i}" for i in range(1, 81)},
        )


if __name__ == "__main__":
    unittest.main()
