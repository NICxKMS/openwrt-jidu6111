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
    command = [sys.executable, "-B", str(ROOT / "scripts/package_build.py"),
               "build", "--channel", args.channel, "--tag", args.tag,
               "--jobs", "8", "--retry-jobs", "4", "--exact-base",
               "--qualification-public-key", str(args.qualification_public_key.absolute()),
               "--key", str(args.key.absolute()),
               "--recipe", str(output / "recipe-optimized"),
               "--output", str(output / "optimized"),
               "--next-profile", str(output / "recipe-experimental"), str(output / "experimental"),
               "adguardhome"]
    if getattr(args, "go_bootstrap", None):
        command[4:4] = ["--go-bootstrap", str(args.go_bootstrap.absolute())]
    log = output / "build.log"
    print(f"Both profiles: one native SDK; log {log}", flush=True)
    with log.open("xb") as stream:
        rc = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT).returncode
    for profile in ("optimized", "experimental"):
        completed = (output / profile / "qualification.json").is_file()
        (output / f"{profile}-exit-status").write_text(f"{0 if completed else rc or 1}\n")
    return rc or int(not all((output / p / "qualification.json").is_file()
                             for p in ("optimized", "experimental")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("stable", "development"), required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--qualification-public-key", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True, help="isolated test signing key")
    parser.add_argument("--go-bootstrap", type=Path, help="Trusted precompiled Linux Go bootstrap root")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    return build_profiles(args)


if __name__ == "__main__":
    sys.exit(main())
