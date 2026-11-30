"""Refresh a sealed OpenWrt checkout against an independently prepared pin.

Compare effective Git trees (upstream plus downstream patches), not commit IDs.
Only generated target state is cleaned; never copy compiled trees or delete dl.
"""
import os
import posixpath
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def git(root, *args, env=None, data=None):
    return subprocess.check_output(["git", "-C", str(root), *args], env=env, input=data)


def effective_tree(root, temporary):
    env = dict(os.environ, GIT_INDEX_FILE=str(temporary / "index"))
    Path(env["GIT_INDEX_FILE"]).unlink(missing_ok=True)
    git(root, "read-tree", "HEAD", env=env)
    git(root, "add", "-A", "--", ".", env=env)
    tree = git(root, "write-tree", env=env).decode().strip()
    if any(entry.startswith(b"160000 ") for entry in git(root, "ls-tree", "-r", "-z", tree).split(b"\0")):
        raise ValueError("Submodule or embedded repository in effective source tree")
    return tree


def other_target(path):
    match = re.fullmatch(r"target/linux/([^/]+)/(.+)", path)
    if match and match[1] not in {"qualcommbe", "generic", "feeds"}:
        return match[1]
    return None


def target_data_scope(path):
    board = other_target(path)
    if not board:
        return None
    relative = path.removeprefix(f"target/linux/{board}/")
    if re.fullmatch(r"(?:dts/.+\.dtsi?|patches-[^/]+/.+\.patch)", relative):
        return relative.split("/", 1)[0]
    if re.fullmatch(r"(?:[^/]+/)?config-(?:default|[0-9.]+)", relative):
        return relative
    return None


BUILD_SOURCE_PATHS = (
    "target/linux/qualcommbe", "target/linux/generic", "target/image",
    "target/sdk", "target/toolchain", "include", "package", "tools",
    "toolchain", "scripts", "config", "Makefile", "rules.mk", "Config.in",
)


def cross_target_links(root, tree):
    """Git grep does not inspect symlink blobs; check their destinations."""
    targets = set()
    entries = git(root, "ls-tree", "-r", "-z", tree, "--", *BUILD_SOURCE_PATHS)
    for entry in entries.split(b"\0"):
        if not entry.startswith(b"120000 "):
            continue
        header, path = entry.split(b"\t", 1)
        blob = header.split()[2].decode()
        link = os.fsdecode(git(root, "cat-file", "blob", blob))
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(os.fsdecode(path)), link))
        match = re.search(r"(?:^|/)target/linux/([^/]+)(?:/|$)", resolved)
        if match:
            targets.add(match[1])
    return targets


def isolated_target_paths(root, trees, paths):
    """Check for explicit cross-target references in relevant build sources.

    Restrict no-clean reuse to target-local data. Makefiles and scripts are
    executable during metadata scanning and are not assumed independent.
    """
    candidates = {}
    for path in paths:
        scope = target_data_scope(path)
        if scope:
            candidates.setdefault(other_target(path), set()).add(scope)
    isolated = set()
    if not candidates:
        return isolated
    linked = set().union(*(cross_target_links(root, tree) for tree in trees))
    for board in candidates:
        if board in linked:
            continue
        # Restrict direct references to the affected data directories/files.
        # A reference to another board's image folder does not imply that
        # its independent kernel patch directory is used. Root references
        # and interpolated paths remain conservative.
        scopes = "|".join(re.escape(scope) for scope in sorted(candidates[board]))
        prefix = rf"(target/linux/|\.\./){re.escape(board)}"
        pattern = prefix + rf'''($|[[:space:]"'),;}}]|/($|[[:space:]"'$*?),;}}]|({scopes})(/|$|[[:space:]"'),;}}])))'''
        for tree in trees:
            result = subprocess.run(
                ["git", "-C", root, "grep", "-q", "-E", "-e", pattern, tree, "--",
                 *BUILD_SOURCE_PATHS],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            if result.returncode not in (0, 1):
                raise ValueError("Cannot verify other-target references")
            if result.returncode == 0:
                break
        else:
            feeds = root / "feeds"
            for feed in sorted(feeds.iterdir()) if feeds.is_dir() else ():
                if not (feed / ".git").is_dir():
                    continue
                result = subprocess.run(["git", "-C", feed, "grep", "-q", "-E", "-e", pattern],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                if result.returncode not in (0, 1):
                    raise ValueError("Cannot verify feed target references")
                if result.returncode == 0:
                    break
            else:
                isolated.add(board)
    return isolated


def cleanup_level(paths, isolated=()):
    """Coarse native levels, intentionally not a custom dependency graph.

    Target-specific DTS and kernel patches do not change host recipes.
    Generic kernel patches and kernel version changes can change exported
    headers; all other unknown build inputs may affect host tools as well.
    """
    level = 0
    for path in paths:
        if path in {"README.md", "CONTRIBUTING.md"} or path.startswith(".github/"):
            required = 0
        elif other_target(path) in isolated and target_data_scope(path):
            required = 0
        elif re.fullmatch(r"target/linux/qualcommbe/(?:dts/.+\.dtsi?|patches-[^/]+/.+\.patch)", path):
            required = 1
        elif re.fullmatch(r"toolchain/(?:gcc|musl|binutils|kernel-headers|fortify-headers|gdb|nasm|mold|wrapper)/.+", path):
            required = 2
        elif re.fullmatch(r"target/linux/generic/(?:kernel-[^/]+|config-[^/]+|(?:backport|pending|hack)-[^/]+/.+\.patch|files(?:-[^/]+)?/.+)", path):
            required = 2
        elif re.fullmatch(r"package/kernel/mac80211/patches/.+\.patch", path) or path.startswith("package/base-files/files/"):
            required = 1
        else:
            required = 3
        level = max(level, required)
    return ("none", "clean", "targetclean", "dirclean")[level]


def atomic_text(path, text):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        name = Path(out.name)
        try:
            out.write(text)
            out.close()
            name.replace(path)
        finally:
            name.unlink(missing_ok=True)


def transition(project, destination, commit, *, check=False):
    metadata = destination / ".git"
    old = (metadata / "jidu6111-source-commit").read_text().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", old) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid source transition commit")
    subprocess.run(["git", "-C", project, "merge-base", "--is-ancestor", old, commit], check=True)
    if old == commit:
        raise ValueError("Source transition needs a new committed input")
    # Feed changes are a separate transition: do not silently change recipes
    # while using a compiled host package cache from the previous pins.
    subprocess.run(["git", "-C", project, "diff", "--quiet", old, commit, "--",
                    "sources/feeds.conf", "sources/feeds"], check=True)
    if git(project, "status", "--porcelain", "--untracked-files=all", "--",
           "sources/openwrt.commit", "sources/openwrt.patch", "sources/openwrt").strip():
        raise ValueError("Preserve uncommitted source inputs before refreshing")
    if subprocess.run(["git", "-C", destination, "symbolic-ref", "-q", "HEAD"],
                      stdout=subprocess.DEVNULL).returncode == 0:
        raise ValueError("The prepared OpenWrt checkout must be detached")
    old_pin = git(project, "show", f"{old}:sources/openwrt.commit")
    old_hash = git(destination, "hash-object", "-t", "commit", "--stdin", data=old_pin).strip()
    if git(destination, "rev-parse", "HEAD").strip() != old_hash:
        raise ValueError("Prepared OpenWrt revision changed")
    if (metadata / "jidu6111-refreshing").exists():
        raise ValueError("An earlier source refresh was interrupted")
    script = Path(__file__).with_name("bootstrap-source.sh")
    def seal():
        return subprocess.check_output(["bash", script, "--seal", str(destination)], text=True).strip()
    expected_seal = (metadata / "jidu6111-source-seal").read_text().strip()
    if seal() != expected_seal:
        raise ValueError("Prepared source contains local edits")
    with tempfile.TemporaryDirectory(prefix="jidu-source-", dir=metadata) as directory:
        temporary = Path(directory)
        candidate = temporary / "project"
        candidate.mkdir()
        # Extract only committed source inputs, never generated build outputs.
        archive = git(project, "archive", commit, "sources/openwrt.commit", "sources/openwrt.patch", "sources/openwrt")
        subprocess.run(["tar", "-xf", "-", "-C", candidate], input=archive, check=True)
        # Bootstrap is always rooted at its own project, including here.
        # Do not redirect a locked live checkout through an environment override.
        (candidate / "scripts").mkdir()
        candidate_script = candidate / "scripts/bootstrap-source.sh"
        shutil.copyfile(script, candidate_script)
        env = dict(os.environ, JIDU6111_OPENWRT_REFERENCE=str(destination))
        subprocess.run(["bash", candidate_script], env=env, check=True)
        new = candidate / "openwrt"
        old_tree = effective_tree(destination, temporary)
        new_tree = effective_tree(new, temporary)
        # An older bootstrap could have copied a downstream overlay into a
        # Git-ignored path. It is not represented in the source seal or diff.
        # Refuse instead of retaining obsolete ignored data or deleting it.
        previous_paths = git(project, "ls-tree", "-r", "--name-only", "-z",
                             f"{old}:sources/openwrt")
        for raw in previous_paths.split(b"\0"):
            if raw:
                relative = os.fsdecode(raw)
                if subprocess.run(["git", "-C", destination, "cat-file", "-e", f"{old_tree}:{relative}"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                    raise ValueError(f"Old downstream overlay is not represented in the effective tree: {relative}")
        # Every explicit downstream overlay must appear in the candidate
        # tree, including paths that could be hidden by Git ignore rules.
        overlay = candidate / "sources/openwrt"
        for path in overlay.rglob("*"):
            if path.is_file() or path.is_symlink():
                relative = path.relative_to(overlay).as_posix()
                git(new, "cat-file", "-e", f"{new_tree}:{relative}")
        pin = git(new, "rev-parse", "HEAD").decode().strip()
        # A temporary commit transports the effective tree and pinned parent
        # via Git. No branch is created in the real checkout.
        carrier = git(new, "-c", "user.name=JIDU source preparation", "-c",
                      "user.email=build@localhost", "commit-tree", new_tree, "-p", pin,
                      "-m", "Temporary effective source tree").decode().strip()
        git(destination, "fetch", "--no-tags", "--no-write-fetch-head", str(new), carrier)
        paths = git(destination, "diff", "--name-only", "-z", "--no-renames", old_tree, new_tree)
        changed = [os.fsdecode(path) for path in paths.split(b"\0") if path]
        isolated = isolated_target_paths(destination, (old_tree, new_tree), changed)
        mode = cleanup_level(changed, isolated)
        # A changed canonical seed can select different host packages,
        # compiler options or target profiles. Do not clean using new paths
        # with an old configuration.
        if git(project, "diff", "--name-only", old, commit, "--", "config/jidu6111.diffconfig").strip():
            mode = "dirclean"
        patch = git(destination, "diff", "--binary", "--full-index", "--no-renames", "--no-ext-diff", old_tree, new_tree)
        if patch:
            git(destination, "apply", "--check", "-", data=patch)
        if seal() != expected_seal:
            raise ValueError("Prepared source changed during transition preparation")
        print(f"Effective source changes: {len(changed)} paths; native cleanup: {mode}", flush=True)
        generated = any((destination / name).exists() for name in ("build_dir", "staging_dir", "bin"))
        if mode != "none" and generated and not (destination / ".config").is_file():
            raise ValueError("Missing configuration for native cleanup")
        if check:
            return
        # Once mutation begins, a hard interruption must fail closed.
        atomic_text(metadata / "jidu6111-refreshing", f"{old}\n{commit}\n")
        if mode != "none" and generated:
            subprocess.run(["make", "-C", destination, mode], check=True)
        if patch:
            git(destination, "apply", "--whitespace=nowarn", "-", data=patch)
        git(destination, "reset", "--mixed", pin)
        if effective_tree(destination, temporary) != new_tree:
            raise ValueError("Refreshed effective source tree differs from prepared candidate")
        atomic_text(metadata / "jidu6111-inputs", (new / ".git/jidu6111-inputs").read_text())
        atomic_text(metadata / "jidu6111-source-commit", commit + "\n")
        atomic_text(metadata / "jidu6111-source-seal", seal() + "\n")
        atomic_text(metadata / "jidu6111-config-required", commit + "\n")
        (metadata / "jidu6111-refreshing").unlink()


if __name__ == "__main__":
    try:
        transition(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], check=sys.argv[4:] == ["--check"])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Source refresh refused: {error}", file=sys.stderr)
        sys.exit(1)
