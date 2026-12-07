"""Keep a small free-space reserve while running a native build.

No estimated total-size threshold, no automatic deletion of compiler state.
Poll each distinct filesystem and terminate only this command's process group.
"""
import argparse
from datetime import datetime
import heapq
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import time

MIB = 1024 * 1024


def reserve():
    value = int(os.environ.get("JIDU6111_RESERVE_MIB", "1536"))
    if not 256 <= value <= 16384:
        raise ValueError("JIDU6111_RESERVE_MIB must be between 256 and 16384")
    return value * MIB


def openwrt_ccache(tree):
    """Monitor the actual configured native cache, not an unused env default."""
    tree = Path(tree).resolve()
    config = (tree / ".config").read_text().splitlines()
    if "CONFIG_CCACHE=y" not in config:
        return []
    values = [line for line in config if line.startswith("CONFIG_CCACHE_DIR=")]
    if not values or values == ['CONFIG_CCACHE_DIR=""']:
        return [tree / ".ccache"]
    if len(values) != 1:
        raise ValueError("Multiple native compiler-cache directories")
    match = re.fullmatch(r'CONFIG_CCACHE_DIR="(/[A-Za-z0-9_./+-]+)"', values[0])
    if not match:
        raise ValueError("Use a simple absolute native compiler-cache path")
    return [Path(match[1])]


def filesystems(paths):
    result = {}
    for raw in paths:
        path = Path(raw).resolve()
        while not path.exists():
            path = path.parent
        result.setdefault(path.stat().st_dev, path)
    return list(result.values())


def check(paths, minimum):
    available = {}
    for path in paths:
        stat = os.statvfs(path)
        free = stat.f_bavail * stat.f_frsize
        available[path] = free
        if free < minimum or (stat.f_files and stat.f_favail < 4096):
            raise RuntimeError(
                f"Low disk space at {path}: {free // MIB} MiB free, "
                f"{stat.f_favail} free inodes; reserve {minimum // MIB} MiB. "
                "Free space and rerun; completed build state is retained."
            )

    return available


def stop(process):
    # The command has its own session; never signal the caller's process group.
    # Allow native make to interrupt recipes before escalating.
    for sig, grace in ((signal.SIGTERM, 5), (signal.SIGKILL, 0)):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            break
        if grace:
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline:
                process.poll()
                try:
                    os.killpg(process.pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                continue
            break
    process.wait()


# OpenWrt's native time.pl emits this when its verbose mode exposes timing.
NATIVE_TIME = re.compile(r"^\s*time: (.+)#(\d+\.\d+)#(\d+\.\d+)#(\d+\.\d+)$")


class BuildLog:
    """Timestamp received lines, not inferred task start/finish events."""
    def __init__(self, started, output=None):
        self.started = self.previous = started
        self.output = output if output is not None else sys.stdout
        self.partial = b""
        self.after_cr = False
        self.slowest = []
        self.sequence = 0

    def emit(self, line):
        now = time.monotonic()
        stamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
        elapsed = now - self.started
        delta = now - self.previous
        self.previous = now
        match = NATIVE_TIME.fullmatch(line)
        if match:
            task, user, system, wall = match.groups()
            self.sequence += 1
            heapq.heappush(self.slowest, (float(wall), self.sequence, task, user, system))
            if len(self.slowest) > 10:
                heapq.heappop(self.slowest)
            line += f" [wall {wall}s; CPU user {user}s, system {system}s]"
        print(f"[{stamp}] [+{delta:.3f}s] [elapsed {elapsed:.3f}s] {line}",
              file=self.output, flush=True)

    def feed(self, data):
        if self.after_cr and data.startswith(b"\n"):
            data = data[1:]
        if not data:
            return
        self.after_cr = data.endswith(b"\r")
        data = self.partial + data
        pos = 0
        for match in re.finditer(rb"\r\n|\r|\n", data):
            self.emit(data[pos:match.start()].decode("utf-8", errors="replace"))
            pos = match.end()
        self.partial = data[pos:]

    def finish(self):
        if self.partial:
            self.emit(self.partial.decode("utf-8", errors="replace"))
            self.partial = b""
        if self.slowest:
            self.emit("Longest observed native OpenWrt tasks (inclusive wall time; parallel tasks overlap):")
            for wall, _, task, user, system in sorted(self.slowest, reverse=True):
                self.emit(f"  {wall:9.2f}s  {task} (CPU user {user}s, system {system}s)")


def run(paths, command, minimum):
    initial = check(paths, minimum)
    if not command:
        return 0
    # Preserve GNU make's jobserver descriptors, if present. The callers
    # normally set explicit -j, but inherited locks must survive the wrapper.
    process = None
    pending = None
    previous = {}
    lowest = dict(initial or {})
    started = time.monotonic()
    log = BuildLog(started)
    selector = selectors.DefaultSelector()

    def sample():
        for path, free in (check(paths, minimum) or {}).items():
            lowest[path] = min(lowest.get(path, free), free)

    def interrupted(signum, frame):
        nonlocal pending
        # Do not raise between spawning the child and storing its handle.
        # The main loop can safely terminate the group once Popen returns.
        pending = signum

    try:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            previous[sig] = signal.signal(sig, interrupted)
        if pending is not None:
            return 128 + pending
        process = subprocess.Popen(command, start_new_session=True, close_fds=False,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        selector.register(process.stdout, selectors.EVENT_READ)
        next_sample = started
        drain_deadline = None
        while True:
            if pending is not None:
                raise InterruptedError(pending, "Build interrupted")
            status = process.poll()
            now = time.monotonic()
            just_exited = status is not None and drain_deadline is None
            if status is not None:
                if just_exited:
                    drain_deadline = now + 1.0
                elif now >= drain_deadline:
                    return status if status >= 0 else 128 - status
            if now >= next_sample or just_exited:
                sample()
                next_sample = now + 1
            # Keep sampling even during quiet builds. Drain already queued
            # output after exit, without hanging on a stray inherited pipe.
            events = selector.select(0 if status is not None else max(0, next_sample - now)) if selector.get_map() else []
            for key, _ in events:
                data = os.read(key.fd, 65536)
                if data:
                    log.feed(data)
                else:
                    selector.unregister(key.fileobj)
            if status is not None and not events:
                return status if status >= 0 else 128 - status
            if status is None and not selector.get_map():
                time.sleep(min(0.1, max(0, next_sample - time.monotonic())))
    except (RuntimeError, OSError, KeyboardInterrupt) as error:
        # Avoid a second termination signal interrupting process-group cleanup.
        for sig in previous:
            signal.signal(sig, signal.SIG_IGN)
        if process is not None:
            stop(process)
        print(error, file=sys.stderr, flush=True)
        return 128 + error.errno if isinstance(error, InterruptedError) else 1
    finally:
        selector.close()
        if process is not None and process.stdout is not None:
            process.stdout.close()
        log.finish()
        for path, free in lowest.items():
            print(f"Build space sample {path}: start {initial[path] // MIB} MiB, "
                  f"lowest {free // MIB} MiB; elapsed {time.monotonic() - started:.1f}s",
                  file=sys.stderr, flush=True)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", action="append", required=True)
    parser.add_argument("--openwrt-ccache", type=Path, help="also monitor configured local ccache")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if args.check == bool(command):
        parser.error("choose --check or a command after --")
    try:
        paths = args.path + (openwrt_ccache(args.openwrt_ccache) if args.openwrt_ccache else [])
        return run(filesystems(paths), command, reserve())
    except (OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
