"""Keep a small free-space reserve while running a native build.

No estimated total-size threshold, no automatic deletion of compiler state.
Poll each distinct filesystem and terminate only this command's process group.
"""
import argparse
import os
from pathlib import Path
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
        process = subprocess.Popen(command, start_new_session=True, close_fds=False)
        while True:
            if pending is not None:
                raise InterruptedError(pending, "Build interrupted")
            status = process.poll()
            if status is not None:
                sample()
                return status if status >= 0 else 128 - status
            sample()
            time.sleep(1)
    except (RuntimeError, OSError, KeyboardInterrupt) as error:
        # Avoid a second termination signal interrupting process-group cleanup.
        for sig in previous:
            signal.signal(sig, signal.SIG_IGN)
        if process is not None:
            stop(process)
        print(error, file=sys.stderr, flush=True)
        return 128 + error.errno if isinstance(error, InterruptedError) else 1
    finally:
        for path, free in lowest.items():
            print(f"Build space sample {path}: start {initial[path] // MIB} MiB, "
                  f"lowest {free // MIB} MiB; elapsed {time.monotonic() - started:.1f}s",
                  file=sys.stderr, flush=True)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", action="append", required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if args.check == bool(command):
        parser.error("choose --check or a command after --")
    try:
        return run(filesystems(args.path), command, reserve())
    except (OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
