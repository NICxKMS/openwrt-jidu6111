#!/usr/bin/env python3
"""Qualify AdGuard Home profiles against one exact SDK with test-only signing."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def build_profiles(args):
    output = args.output.absolute()
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    for profile in ("optimized", "experimental"):
        recipe = output / f"recipe-{profile}"
        subprocess.run([sys.executable, "-B", str(ROOT / "scripts/materialize-adguardhome.py"),
                        profile, str(recipe)], check=True)
    results = []
    for profile in ("optimized", "experimental"):
        destination = output / profile
        recipe = output / f"recipe-{profile}"
        rc = 1
        for jobs in (8, 4):
            log = output / f"{profile}-{jobs}jobs.log"
            print(f"{profile}: qualifying with {jobs} jobs; log {log}", flush=True)
            command = [sys.executable, "-B", str(ROOT / "scripts/package_build.py"),
                       "build", "--channel", args.channel, "--tag", args.tag,
                       "--jobs", str(jobs), "--exact-base",
                       "--qualification-public-key", str(args.qualification_public_key.absolute()),
                       "--key", str(args.key.absolute()), "--recipe", str(recipe),
                       "--output", str(destination), "adguardhome"]
            with log.open("xb") as stream:
                rc = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT).returncode
            if rc == 0 or destination.exists() or rc < 0:
                break
        (output / f"{profile}-exit-status").write_text(f"{rc}\n")
        results.append(rc == 0)
    return 0 if all(results) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("stable", "development"), required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--qualification-public-key", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True, help="isolated test signing key")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    return build_profiles(args)


if __name__ == "__main__":
    sys.exit(main())
