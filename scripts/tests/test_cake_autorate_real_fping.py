"""Exercise the actual patched Bash input guard with real fping 5.3 output."""
from pathlib import Path
import subprocess
import unittest

PATCH = Path(__file__).resolve().parents[2] / 'sources/supplements/cake-autorate/patches/100-atomic-fping-and-validate-samples.patch'


def patched_guard(prefix, closing):
    additions = '\n'.join(line[1:] for line in PATCH.read_text().splitlines()
                          if line.startswith('+') and not line.startswith('+++'))
    start = additions.index(prefix)
    end = additions.index(closing, start) + len(closing)
    return additions[start:end]


def accepted(line, guard):
    script = (
        'set -u\n'
        'IFS=" ,"\n'
        'declare -A last_timestamp_reflectors_us\n'
        "last_timestamp_reflectors_us['1.1.1.1']=123\n"
        "last_timestamp_reflectors_us['2606:4700:4700::1111']=123\n"
        'read -r -a command <<< "$1"\n'
        + guard + '\n'
        'then\n  printf YES\nelse\n  printf NO\nfi\n'
    )
    result = subprocess.run(['bash', '-c', script, 'test', line],
                            capture_output=True, text=True, timeout=3, check=True)
    return result.stdout == 'YES'


class RealFpingParser(unittest.TestCase):
    def test_valid_fping5_ipv4_ipv6_lines(self):
        guard = patched_guard('if ((${#command[@]} == 12)) &&',
                              'last_timestamp_reflectors_us[${command[1]}]+present} ]]')
        for line in (
            '[1796616240.28997] 1.1.1.1 : [0], 64 bytes, 41.8 ms (41.8 avg, 0% loss)',
            '[1796616240.38577] 2606:4700:4700::1111 : [0], 64 bytes, 37.5 ms (37.5 avg, 0% loss)',
        ):
            with self.subTest(line=line):
                self.assertTrue(accepted(line, guard), line)

    def test_malformed_fping_lines_rejected(self):
        guard = patched_guard('if ((${#command[@]} == 12)) &&',
                              'last_timestamp_reflectors_us[${command[1]}]+present} ]]')
        for line in (
            '[1796616240.28997] 1.1.1.1 : [0], 64 bytes, bytes ms (41.8 avg, 0% loss)',
            '[1796616240.28997] 1.1.1.1 : [0], 64 bytes, 41.8 ms',
            '[1796616240.28997] 9.9.9.9 : [0], 64 bytes, 41.8 ms (41.8 avg, 0% loss)',
            '[1796616240.28997] 1.1.1.1 : [S179], 64 bytes, 41.8 ms (41.8 avg, 0% loss)',
            'SARS 12000 34000',
            '[1796616240.28997] 1.1.1.1 : [0], 64 bytes, -1 ms (-1 avg, 0% loss)',
        ):
            with self.subTest(line=line):
                self.assertFalse(accepted(line, guard), line)

    def test_interleaved_rate_sample_rejected(self):
        guard = patched_guard('if ((${#command[@]} == 3)) &&', '[0-9]{0,8})$ ]]')
        self.assertTrue(accepted('SARS 42000 39000', guard))
        self.assertTrue(accepted('SARS 0 1', guard))
        self.assertFalse(accepted('SARS 08 09', guard))
        self.assertFalse(accepted('SARS 08 1', guard))
        self.assertFalse(accepted('SARS 1 08', guard))
        self.assertFalse(accepted('SARS 000 1', guard))
        self.assertFalse(accepted('SARS 1 000', guard))
        self.assertFalse(accepted('SARS 1234567890 39000', guard))
        self.assertFalse(accepted('SARS 42bytes 39000', guard))
        self.assertFalse(accepted('SARS S1796617000 39000', guard))
        self.assertFalse(accepted('SARS 42000', guard))


if __name__ == '__main__':
    unittest.main()
