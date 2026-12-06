"""Shared package planning, inventory snapshots and transaction verification."""
from copy import deepcopy
import ipaddress
import re
import secrets
import subprocess
from threading import Lock, RLock, Thread
import time

PLAN_TTL = 300

def apk_operations(output):
    """Exact native action lines, excluding progress counters."""
    return sorted(re.findall(r"^\(\s*\d+/\s*\d+\) (\w+) (\S+) \(([^)\n]*)\)$", output, re.MULTILINE))


def versions(inventory):
    return {name: item["version"] for name, item in inventory.items()}


def expected_inventory(snapshot, changes):
    return versions(snapshot) | {item["name"]: item["version"] for item in changes}


def reviewed_changes(output, names, available, *, upgrade=False, engine_switch=None):
    """Validate native APK's proposed actions; both installer UIs use this."""
    operations = apk_operations(output)
    if engine_switch is not None:
        old, new, action = engine_switch
        if names != ["adguardhome"] or operations != [(action, "adguardhome", f"{old} -> {new}")]:
            raise ValueError("Engine switching must change only the exact reviewed AdGuard Home version.")
        if available.get("adguardhome", {}).get("version") != new:
            raise ValueError("The engine feed no longer matches the reviewed version.")
    changes = []
    for action, name, detail in operations:
        entry = available.get(name, {})
        size = entry.get("installed-size", 0)
        if not isinstance(size, int) or size < 0:
            size = 0
        changes.append({"action": action, "name": name, "version": detail.split(" -> ")[-1],
                        "requested": name in names, "size": size})
    if engine_switch is not None:
        return changes, sum(change["size"] for change in changes)
    requested = {name: "Upgrading" if upgrade else "Installing" for name in names}
    actions = {change["name"]: change["action"] for change in changes}
    if (any(actions.get(name) != action for name, action in requested.items())
            or any(change["name"] == "kernel" or change["name"] not in available
                   or change["action"] not in {"Installing", "Upgrading"}
                   or change["version"] != available[change["name"]]["version"] for change in changes)):
        raise ValueError("APK could not plan the requested packages without other unexpected changes.")
    if len(changes) != len({item["name"] for item in changes}):
        raise ValueError("APK could not plan the requested packages without other unexpected changes.")
    return changes, sum(change["size"] for change in changes)


def adguard_state(remote, *, timeout=15):
    """Read service state and actual DNS bindings without changing the router."""
    script = """. /lib/functions.sh
. /lib/functions/procd.sh
uci_validate_section adguardhome adguardhome config 'enabled:bool:0' >/dev/null 2>&1 || exit 1
printf 'uci=%s\\n' "$enabled"
if /etc/init.d/adguardhome enabled >/dev/null 2>&1; then echo boot=1; else echo boot=0; fi
if /etc/init.d/adguardhome status adguardhome >/dev/null 2>&1; then echo running=1; else echo running=0; fi
current=0
pids=$(pidof AdGuardHome)
if [ -n "$pids" ]; then
    current=1
    installed=$(stat -Lc '%d:%i' /usr/bin/AdGuardHome) || exit 1
    for pid in $pids; do
        [ "$(stat -Lc '%d:%i' "/proc/$pid/exe")" = "$installed" ] || current=0
    done
fi
printf 'current=%s\\n' "$current"
netstat -lnp 2>/dev/null
"""
    result = remote(["sh", "-c", script], capture=True, check=False, timeout=timeout)
    if result.returncode:
        raise RuntimeError("Could not read AdGuard Home runtime state.")
    rows = result.stdout.splitlines()
    if (len(rows) < 4 or rows[0] not in {"uci=", "uci=0", "uci=1"} or
            any(rows[i] not in {key + "=0", key + "=1"}
                for i, key in enumerate(("boot", "running", "current"), 1))):
        raise RuntimeError("Unexpected AdGuard Home runtime state.")
    bindings = set()
    for row in rows[4:]:
        fields = row.split()
        if len(fields) < 6 or fields[0] not in {"tcp", "udp", "tcp6", "udp6"} or not fields[-1].endswith("/AdGuardHome"):
            continue
        address, sep, port = fields[3].rpartition(":")
        if not sep:
            continue
        try:
            addr = ipaddress.ip_address(address.strip("[]"))
            port = int(port)
            if not 1 <= port <= 65535:
                continue
        except ValueError:
            continue
        bindings.add((fields[0].removesuffix("6"), str(addr), port))
    # Standard router DNS uses 53. For a custom plaintext DNS port require
    # one unambiguous port served by both transports (not an admin TCP port).
    tcp = {port for proto, _, port in bindings if proto == "tcp"}
    udp = {port for proto, _, port in bindings if proto == "udp"}
    common = tcp & udp
    port = 53 if 53 in common else next(iter(common)) if len(common) == 1 else None
    bindings = {binding for binding in bindings if binding[2] == port}
    return {"enabled": rows[0][4:], "boot": rows[1] == "boot=1",
            "running": rows[2] == "running=1", "current": rows[3] == "current=1",
            "bindings": bindings}


def dns_records_complete(message, offset):
    """Check bounded DNS resource-record framing, not upstream resolution."""
    def name_end(start):
        pos, end, expanded = start, None, 0
        seen = set()
        while pos < len(message) and pos not in seen:
            seen.add(pos)
            length = message[pos]
            if length == 0:
                return end if end is not None else pos + 1
            if length & 0xC0 == 0xC0:
                if pos + 1 >= len(message):
                    break
                pointer = ((length & 0x3F) << 8) | message[pos + 1]
                if not 12 <= pointer < pos:
                    break
                if end is None:
                    end = pos + 2
                pos = pointer
                continue
            expanded += length + 1
            if length > 63 or expanded >= 255 or pos + 1 + length >= len(message):
                break
            pos += length + 1
        return None

    counts = sum(int.from_bytes(message[i:i + 2], "big") for i in (6, 8, 10))
    # Each resource record needs at least a root name and ten fixed bytes.
    if counts > (len(message) - offset) // 11:
        return False
    for _ in range(counts):
        end = name_end(offset)
        if end is None or end + 10 > len(message):
            return False
        kind = int.from_bytes(message[end:end + 2], "big")
        rrclass = int.from_bytes(message[end + 2:end + 4], "big")
        size = int.from_bytes(message[end + 8:end + 10], "big")
        if kind == 0 or (rrclass == 1 and kind in (1, 28) and size != {1: 4, 28: 16}[kind]):
            return False
        offset = end + 10 + size
        if offset > len(message):
            return False
    return offset == len(message)


def dns_probe(remote, binding, *, timeout):
    proto, addr, port = binding
    if addr == "0.0.0.0":
        addr = "127.0.0.1"
    elif addr == "::":
        addr = "::1"
    if proto == "udp":
        server = f"[{addr}]:{port}" if ":" in addr else f"{addr}:{port}"
        result = remote(["nslookup", "-type=a", "example.org", server], capture=True,
                        check=False, timeout=timeout)
        if result.returncode == 0:
            return True
        # BusyBox reports a valid NXDOMAIN as exit status 1. A filtering
        # resolver may deliberately return it; do not confuse that with
        # transport failure, timeout or SERVFAIL.
        output = (result.stdout or "") + "\n" + (result.stderr or "")
        return result.returncode == 1 and bool(re.search(
            r"^\*\* server can't find example\.org: NXDOMAIN\s*$", output, re.MULTILINE))

    # One ordinary TCP DNS A query, using the router's existing BusyBox nc
    # and hexdump. Bound the response; check the complete framed DNS reply,
    # matching ID, response bit and question. Positive and intentional
    # negative answers both establish that the resolver is responding.
    script = r"""printf '\000\035\022\064\001\000\000\001\000\000\000\000\000\000\007example\003org\000\000\001\000\001' |
        timeout 3 nc "$1" "$2" | head -c 4098 | hexdump -v -e '1/1 "%02x"'"""
    result = remote(["sh", "-c", script, "dns-probe", addr, str(port)],
                    capture=True, check=False, timeout=timeout)
    if result.returncode:
        return False
    try:
        response = bytes.fromhex(result.stdout)
    except ValueError:
        return False
    if not (len(response) >= 31 and int.from_bytes(response[:2], "big") == len(response) - 2
            and response[2:4] == b"\x12\x34" and response[4] & 0xFA == 0x80
            and response[6:8] == b"\x00\x01"
            and response[14:31] == b"\x07example\x03org\x00\x00\x01\x00\x01"):
        return False
    rcode = response[5] & 0x0F
    return rcode in (0, 3) and dns_records_complete(response[2:], 29)


def adguard_health(remote, before):
    """Bounded post-upgrade check, preserving deliberate disabled states."""
    if before is None:
        return "Fresh installation: enable and configure AdGuard Home explicitly."
    if before["running"] and not before["bindings"]:
        return "Previous DNS port or bindings could not be determined; verify manually."
    error = "AdGuard Home health could not be verified."
    deadline = time.monotonic() + 35

    def remaining(limit):
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError("AdGuard Home health deadline expired")
        return min(seconds, limit)

    while time.monotonic() < deadline:
        try:
            after = adguard_state(remote, timeout=remaining(15))
            if before["enabled"] != after["enabled"] or before["boot"] != after["boot"]:
                return "AdGuard Home enable/boot state changed; inspect the preserved configuration."
            if not before["running"] and before["enabled"] != "1":
                return "disabled" if not after["running"] else "Previously disabled AdGuard Home started unexpectedly."
            if not after["running"] or not after["current"]:
                error = "AdGuard Home is not running the installed binary."
            elif not after["bindings"] or not before["bindings"].issubset(after["bindings"]):
                error = "AdGuard Home DNS bindings could not be preserved or verified."
            else:
                for binding in sorted(before["bindings"] or after["bindings"]):
                    if not dns_probe(remote, binding, timeout=remaining(8)):
                        error = "AdGuard Home DNS query failed after the package change."
                        break
                else:
                    if time.monotonic() <= deadline:
                        return ""
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            error = "AdGuard Home runtime/DNS verification could not be completed."
        time.sleep(max(0, min(2, deadline - time.monotonic())))
    return error


class PackageSession:
    def __init__(self, router, kernel, installed, available, featured, remote, apk, refresh, resources,
                 *, feed_label="Signed package feed", verify_identity=lambda: True, profile=None, identity=None, explicit_packages=(), engine_switch_pair=None, engine_switch_resolver=None):
        self.router = router
        self.kernel = kernel
        self.feed_label = feed_label
        self.identity = identity or {}
        self.verify_identity = verify_identity
        self.profile = profile
        self.requested = self.read_requested()
        self.installed = deepcopy(installed)
        self.available = available
        self.featured = featured
        self.explicit_packages = frozenset(explicit_packages)
        self.engine_switch_pair = engine_switch_pair
        self.engine_switch_resolver = engine_switch_resolver
        self.remote = remote
        self.apk = apk
        self.refresh = refresh
        self.resources = resources
        self.metrics = resources()
        self.checked_at = time.time()
        self.connected = True
        self.preview = None
        self.install_plan = None
        self.closing = False
        self.lock = Lock()
        self.state_lock = RLock()
        self.history = {}
        self.operations = []
        self.operation_tail = ""
        self.evidence_incomplete = False
        self.job = None
        self.update_versions = None
        self.updates = set()
        self.refresh_updates()

    def read_requested(self):
        """APK world describes requested constraints, including firmware defaults."""
        if self.profile is None:
            return None
        try:
            return set(self.profile())
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return None

    def compare_updates(self, installed):
        pairs = {
            name: (package["version"], self.available[name]["version"])
            for name, package in installed.items()
            if name != "kernel" and name in self.available and package["version"] != self.available[name]["version"]
        }
        if pairs == self.update_versions:
            return self.updates, pairs
        if not pairs:
            return set(), pairs
        compare = 'while [ "$#" -ge 2 ]; do apk version --test -- "$1" "$2" || exit; shift 2; done'
        arguments = [version for pair in pairs.values() for version in pair]
        try:
            result = self.remote(["sh", "-c", compare, "apk-versions", *arguments],
                                 capture=True, check=False, stderr=subprocess.STDOUT)
        except (OSError, subprocess.SubprocessError):
            return set(), None
        comparisons = result.stdout.splitlines()
        if result.returncode or len(comparisons) != len(pairs) or set(comparisons) - {"<", "=", ">"}:
            return set(), None
        return {name for name, order in zip(pairs, comparisons) if order == "<"}, pairs

    def refresh_updates(self):
        self.updates, self.update_versions = self.compare_updates(self.installed)

    def can_switch_engine(self):
        if self.engine_switch_pair is None:
            return False
        old, new, _ = self.engine_switch_pair
        return (self.installed.get("adguardhome", {}).get("version") == old and
                self.available.get("adguardhome", {}).get("version") == new)

    def catalog(self):
        with self.state_lock:
            return self._catalog()

    def _catalog(self):
        entries = self.available | {
            name: entry for name, entry in self.installed.items() if name not in self.available
        }
        return {
            "router": self.router,
            "kernel": self.kernel,
            "feed_label": self.feed_label,
            "identity": self.identity,
            "resources": self.metrics,
            "checked_at": self.checked_at,
            "connected": self.connected,
            "updates_checked": self.update_versions is not None,
            "history": self.history_status(),
            "job": self.job_status(),
            "packages": [
                {
                    "name": name,
                    "version": entry["version"],
                    "description": entry.get("description", ""),
                    "installed": self.installed.get(name, {}).get("version"),
                    "requested": (name in self.requested if self.requested is not None
                                  and name in self.installed else None),
                    "installed_depends": self.installed.get(name, {}).get("depends", []),
                    "title": self.featured.get(name),
                    "available": name in self.available,
                    "update_available": name in self.updates and not (
                        name == "adguardhome" and self.can_switch_engine()),
                    "engine_switch_available": name == "adguardhome" and self.can_switch_engine(),
                    "size": entry.get("installed-size"),
                    "download": entry.get("file-size", 0),
                    "depends": entry.get("depends", []),
                    "license": entry.get("license", ""),
                    "url": entry.get("url", ""),
                    "arch": entry.get("arch", ""),
                }
                for name, entry in sorted(entries.items())
            ],
        }

    def sync(self):
        try:
            if not self.verify_identity():
                raise RuntimeError("The router firmware changed. Restart with its matching feed.")
            installed = deepcopy(self.refresh())
            if installed.get("kernel", {}).get("version") != self.kernel:
                raise RuntimeError("The router firmware changed. Restart with its matching feed.")
            metrics = self.resources()
            updates, compared = self.compare_updates(installed)
            requested = self.read_requested()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            with self.state_lock:
                self.connected = False
            raise
        with self.state_lock:
            self.installed = installed
            if self.engine_switch_resolver is not None:
                self.engine_switch_pair = self.engine_switch_resolver(installed)
            self.requested = requested
            self.metrics = metrics
            self.updates, self.update_versions = updates, compared
            self.checked_at = time.time()
            self.connected = True

    def transaction(self, names, *, simulate):
        options = ["--simulate"] if simulate else []
        pinned = [f"{name}={self.available[name]['version']}" for name in names]
        return self.remote(
            [*self.apk, "--progress=no", *options, "add", "--", *pinned],
            capture=True, check=False, stderr=subprocess.STDOUT,
        )

    def has_space(self, size):
        free = self.metrics.get("storage", {}).get("free")
        return free is None or size <= free

    def review(self, payload):
        self.preview = None
        if self.busy() or (self.job and self.job["state"] == "unverified"):
            return 409, {"message": "Verify the previous installation before starting another."}
        names = payload.get("names")
        upgrade = payload.get("upgrade", False)
        switch = payload.get("engine_switch", False)
        if (
            not isinstance(upgrade, bool) or not isinstance(switch, bool) or (upgrade and switch)
            or not isinstance(names, list)
            or not names or len(names) > len(self.available)
            or any(not isinstance(name, str) or name == "kernel" or name not in self.available for name in names)
        ):
            return 400, {"message": "Choose packages from the signed feed."}
        if switch and names != ["adguardhome"]:
            return 400, {"message": "Select only AdGuard Home to switch engines."}
        if upgrade and len(names) != 1:
            return 400, {"message": "Choose one installed package to update."}
        self.sync()
        if switch:
            if not self.can_switch_engine():
                return 400, {"message": "Select a matching signed engine feed and an installed supported profile."}
        elif upgrade:
            if names[0] == "adguardhome" and self.can_switch_engine():
                return 400, {"message": "Use Switch engine to change filtering profiles explicitly."}
            if names[0] not in self.installed:
                return 400, {"message": "Choose one installed package to update."}
            if self.update_versions is None:
                return 503, {"message": "Package versions could not be checked. Refresh and try again."}
            if names[0] not in self.updates:
                return 400, {"message": "This signed feed has no newer version of the selected package."}
        else:
            names = list(dict.fromkeys(name for name in names if name not in self.installed))
            if not names:
                return 400, {"message": "Those packages are already installed."}
        result = self.transaction(names, simulate=True)
        if result.returncode:
            return 422, {"message": "APK could not resolve these packages.", "output": result.stdout}
        preview_id = secrets.token_urlsafe(18)
        try:
            changes, size = reviewed_changes(result.stdout, names, self.available, upgrade=upgrade,
                                             engine_switch=self.engine_switch_pair if switch else None)
        except ValueError as error:
            return 422, {"message": str(error), "output": result.stdout}
        if any(change["name"] in self.explicit_packages and not change["requested"] for change in changes):
            return 422, {"message": "Select AdGuard Home explicitly before changing its engine.",
                         "output": result.stdout}
        if not self.has_space(size):
            return 422, {"message": "The selected packages exceed the router's free storage."}
        self.preview = {
            "size": size, "upgrade": upgrade, "engine_switch": switch,
            "id": preview_id, "names": names, "output": result.stdout,
            "snapshot": deepcopy(self.installed),
            "expires": time.monotonic() + PLAN_TTL,
            "expires_at": time.time() + PLAN_TTL,
            "changes": changes,
        }
        return 200, {
            "id": preview_id, "names": names, "output": result.stdout, "changes": changes,
            "engine_switch": switch,
            "size": size, "expires_at": self.preview["expires_at"],
            "storage": self.metrics.get("storage"), "catalog": self.catalog(),
        }

    def install(self, payload):
        requested_id = payload.get("id")
        with self.state_lock:
            if isinstance(requested_id, str) and requested_id in self.history:
                return 200, deepcopy(self.history[requested_id])
            if self.busy() or (self.job and self.job["state"] == "unverified"):
                return 409, {"message": "An installation requires verification first."}
        if not self.preview or self.preview["id"] != payload.get("id"):
            return 409, {"message": "Review the packages again to get a current installation plan."}
        preview = self.preview
        self.preview = None
        if time.monotonic() >= preview["expires"]:
            return 409, {"message": "The plan expired. Review the queue again."}
        self.sync()
        if self.installed != preview["snapshot"]:
            return 409, {"message": "Packages on the router changed. Review the queue again."}
        if not self.has_space(preview["size"]):
            return 409, {"message": "The selected packages exceed the router's current free storage."}
        result = self.transaction(preview["names"], simulate=True)
        if result.returncode or result.stdout != preview["output"]:
            return 409, {"message": "The installation plan changed. Review the queue again."}
        with self.state_lock:
            self.install_plan = preview
            self.operations = []
            self.operation_tail = ""
            self.evidence_incomplete = False
            self.job = {
                "id": secrets.token_urlsafe(12), "state": "running", "output": "",
                "names": preview["names"], "started": time.time(), "success": None,
                "preview_id": preview["id"], "apk_exit": None,
                "adguard_health": "pending" if any(c["name"] == "adguardhome" for c in preview["changes"]) and "adguardhome" in preview["snapshot"] else None,
                "versions": {name: self.available[name]["version"] for name in preview["names"]},
                "upgrade": preview["upgrade"],
                "engine_switch": preview["engine_switch"],
                "message": ("Switching AdGuard Home engine…" if preview["engine_switch"] else
                            "Updating the selected package…" if preview["upgrade"] else
                            "Installing packages on the router…"),
            }
            self.history[preview["id"]] = self.job
            # Keep bounded session history; old plan IDs cannot be admitted again.
            if len(self.history) > 20:
                del self.history[next(iter(self.history))]
        try:
            Thread(target=self.run_install, args=(preview["names"],), daemon=True).start()
        except RuntimeError:
            with self.state_lock:
                self.job.update(state="finished", success=False, finished=time.time(),
                                message="The installation worker could not start. Review again.")
        return 202, self.job_status()

    def job_status(self):
        with self.state_lock:
            return deepcopy(self.job) if self.job else None

    def find_job(self, job_id):
        with self.state_lock:
            return next((deepcopy(job) for job in self.history.values() if job["id"] == job_id), None)

    def history_status(self):
        with self.state_lock:
            return [{key: value for key, value in job.items() if key != "output"}
                    for job in reversed(self.history.values())]

    def append_output(self, line):
        with self.state_lock:
            self.job["output"] = (self.job["output"] + line)[-262144:]
            lines = (self.operation_tail + line).split("\n")
            self.operation_tail = lines.pop()
            if len(self.operation_tail) > 262144:
                self.evidence_incomplete = True
                self.operation_tail = ""
            operations = apk_operations("\n".join(lines))
            # A reviewed transaction can contain at most one action per
            # package. Bound operation evidence independently of UI output.
            if len(self.operations) + len(operations) > len(self.available):
                self.evidence_incomplete = True
            else:
                self.operations.extend(operations)

    def reconcile_inventory(self):
        # Called with state_lock held after a successful installed-package read.
        job = self.job
        if job["apk_exit"] is None:
            # The SSH client may have stopped while APK is still running on
            # the router. A read-only inventory cannot prove completion.
            job.update(state="unverified", success=None,
                       message="APK exit status was lost. Check the router, then restart this installer before retrying.")
            return
        plan = self.install_plan
        matched = (not self.evidence_incomplete and versions(self.installed) == expected_inventory(plan["snapshot"], plan["changes"])
                   and sorted(self.operations + apk_operations(self.operation_tail)) == apk_operations(plan["output"]))
        success = matched and job["apk_exit"] == 0
        runtime = job.get("adguard_health")
        if success and runtime not in (None, "", "disabled"):
            job.update(state="finished", success=False,
                       message="APK changed, but DNS runtime verification failed: " + runtime)
            return
        if success:
            message = ("AdGuard Home package changed; disabled state preserved." if runtime == "disabled"
                       else "Engine package changed and DNS runtime verified." if job.get("engine_switch")
                       else "Package updated." if job["upgrade"] else "Packages installed.")
        elif job["apk_exit"] not in (None, 0):
            message = "APK reported an error during the reviewed changes. Check the log."
        else:
            message = "The transaction could not be verified against the reviewed package changes."
        job.update(state="finished", success=success, message=message)

    def run_install(self, names):
        code = None
        attempted = False
        verified = False
        try:
            plan = self.install_plan
            self.sync()
            if (self.installed != plan["snapshot"] or not self.has_space(plan["size"])):
                raise ValueError("Router state changed before installation. Review the packages again.")
            check = self.transaction(names, simulate=True)
            if check.returncode or check.stdout != plan["output"]:
                raise ValueError("Installation plan changed before execution.")
            if time.monotonic() >= plan["expires"]:
                raise ValueError("The reviewed plan expired before execution.")
            pinned = [f"{name}={self.available[name]['version']}" for name in names]
            check_adguard = self.job.get("adguard_health") is not None
            before = adguard_state(self.remote) if check_adguard else None
            attempted = True
            result = self.remote(
                [*self.apk, "--progress=no", "add", "--", *pinned],
                on_output=self.append_output, timeout=900,
            )
            code = None if result == 255 else result
            if code == 0 and check_adguard:
                health = adguard_health(self.remote, before)
                with self.state_lock:
                    self.job["adguard_health"] = health
            self.sync()
            verified = True
        except Exception as error:
            with self.state_lock:
                self.connected = False
            self.append_output(f"\n{error}\n")
        with self.state_lock:
            self.job.update(apk_exit=code, finished=time.time())
            if not attempted:
                self.job.update(state="finished", success=False,
                                message="The installation did not start. Refresh and review the packages again.")
            elif code is None:
                self.job.update(state="unverified", success=None,
                                message="APK exit status was lost. Check the router, then restart this installer before retrying.")
            elif verified:
                self.reconcile_inventory()
            else:
                self.job.update(
                    state="unverified", success=None,
                    message="The result is unverified. Select Refresh to check the installed package versions.",
                )

    def busy(self):
        job = self.job_status()
        return job and job["state"] == "running"

    def refresh_catalog(self):
        self.preview = None
        try:
            self.sync()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            self.connected = False
            return 503, {"message": "The router could not be reached. Check its connection, then try Refresh."}
        with self.state_lock:
            if self.job and self.job["state"] == "unverified":
                self.reconcile_inventory()
        return 200, self.catalog()
