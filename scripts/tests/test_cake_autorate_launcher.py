"""Exercise the actual patched fping launch under concurrent fragmented writes."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PATCH = (Path(__file__).resolve().parents[2]
         / "sources/supplements/cake-autorate/patches/100-atomic-fping-and-validate-samples.patch")


class FpingLaunchIntegration(unittest.TestCase):
    def test_production_launch_hunk_frames_real_subprocess_output(self):
        additions = [line[1:] for line in PATCH.read_text().splitlines()
                     if line.startswith("+") and not line.startswith("+++")]
        marker = "$" + "{ping_prefix_string} fping"
        start = next(i for i, line in enumerate(additions)
                     if marker in line and "> >(" in line)
        launcher_lines = additions[start:start + 5]
        self.assertEqual(launcher_lines[-1].strip(), ") &")
        self.assertIn("while IFS= read -r fping_line; do",
                      "\n".join(launcher_lines))
        launcher = "\n".join(launcher_lines)

        with tempfile.TemporaryDirectory() as temp:
            fake_fping = Path(temp) / "fping"
            fake_fping.write_text(
                "#!/bin/bash\n"
                "for ((i=1; i<=80; i++)); do\n"
                "  printf 'FPING-%d-part-' \"$i\"\n"
                "  sleep 0.001\n"
                "  printf 'end-%d\\n' \"$i\"\n"
                "done\n"
            )
            fake_fping.chmod(0o755)

            script = (
                "set -euo pipefail\n"
                "exec {main_fd}<> <(:)\n"
                "ping_prefix_string=''\n"
                "ping_extra_args=''\n"
                "reflector_ping_interval_ms=400\n"
                "ping_response_interval_ms=100\n"
                "reflectors=('1.1.1.1')\n"
                "no_pingers=1\n"
                + launcher + "\n"
                "ping_pid=$!\n"
                "(\n"
                "  for ((i=1; i<=80; i++)); do\n"
                "    printf 'SARS %d %d\\n' \"$i\" \"$i\" >&\"$main_fd\"\n"
                "  done\n"
                ") &\n"
                "rate_pid=$!\n"
                "for ((i=0; i<160; i++)); do\n"
                "  IFS= read -r -t 3 -u \"$main_fd\" line || exit 51\n"
                "  printf '%s\\n' \"$line\"\n"
                "done\n"
                "wait \"$ping_pid\" \"$rate_pid\"\n"
            )
            env = dict(os.environ, PATH=temp + os.pathsep + os.environ["PATH"])
            result = subprocess.run(
                ["bash", "-c", script], env=env, capture_output=True,
                text=True, timeout=20, check=True,
            )

        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 160, result.stderr)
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
