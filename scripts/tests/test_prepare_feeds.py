"""Exercise pinned acquisition and index ordering with real local Git remotes."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "prepare-feeds.sh"


class PrepareFeedsTests(unittest.TestCase):
    def test_fetches_exact_pins_and_indexes_only_patched_feeds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            (project / "scripts").mkdir(parents=True)
            shutil.copyfile(SCRIPT, project / "scripts/prepare-feeds.sh")
            tree = project / "openwrt"
            (tree / "scripts").mkdir(parents=True)
            sources = project / "sources"
            (sources / "feeds").mkdir(parents=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "JIDU6111_OPENWRT_REFERENCE"}
            env.update(GIT_CONFIG_GLOBAL=str(root / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")

            def git(repo, *args):
                return subprocess.check_output(["git", "-C", str(repo), *args], env=env, text=True).strip()

            pins = {}
            for name in ("packages", "luci"):
                remote = root / name
                remote.mkdir()
                git(remote, "init", "-q", "-b", "main")
                git(remote, "config", "user.name", "Fixture")
                git(remote, "config", "user.email", "fixture@example.invalid")
                (remote / "recipe").write_text("pinned\n")
                git(remote, "add", "recipe")
                git(remote, "commit", "-qm", "pin")
                pins[name] = git(remote, "rev-parse", "HEAD")
                if name == "packages":
                    (remote / "recipe").write_text("patched\n")
                    patch_text = subprocess.check_output(["git", "-C", str(remote), "diff"], env=env)
                    (sources / "feeds/packages.patch").write_bytes(patch_text)
                (remote / "recipe").write_text("newer\n")
                git(remote, "commit", "-qam", "newer default branch")
                git(remote, "config", "--global", f"url.{remote.as_uri()}.insteadOf", f"https://fixture.invalid/{name}")
            (sources / "feeds.conf").write_text("".join(f"src-git {name} https://fixture.invalid/{name}^{pin}\n" for name, pin in pins.items()))
            feeds = tree / "scripts/feeds"
            feeds.write_text('''#!/bin/bash
set -eu
printf '%s\\n' "$*" >> calls
if [[ $1 == update ]]; then
    [[ $* == 'update -ai' ]]
    [[ $(cat feeds/packages/recipe) == patched ]]
    [[ $(cat feeds/luci/recipe) == pinned ]]
fi
''')
            feeds.chmod(0o755)
            cmd = ["bash", str(project / "scripts/prepare-feeds.sh")]
            for _ in range(2):
                result = subprocess.run(cmd, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for name, pin in pins.items():
                    self.assertEqual(git(tree / "feeds" / name, "rev-parse", "HEAD"), pin)
            self.assertEqual((tree / "calls").read_text().splitlines(), ["update -ai", "install -a", "uninstall fwknop luci-app-fwknopd"] * 2)
            subprocess.run(cmd + ["--check"], env=env, check=True)
            self.assertFalse(list((tree / "feeds").glob(".jidu-feed.*")))
