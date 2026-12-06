"""Package review rejects known insufficient router storage."""

from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from package_transactions import PackageSession, adguard_state, adguard_health, dns_probe


class PackageDashboardTests(unittest.TestCase):
    def setUp(self):
        self.installed = {"kernel": {"version": "6.18.60~test-r1"}}
        self.available = {"htop": {"version": "1.0-r1", "installed-size": 100}}
        self.free = 100
        self.remote_calls = []
        self.comparison = "<"
        self.batch_output = None
        self.plan = "(1/1) Installing htop (1.0-r1)\n"
        self.dashboard = PackageSession(
            "192.0.2.1", self.installed["kernel"]["version"], self.installed,
            self.available, {}, self.remote, ["apk"], lambda: self.installed,
            lambda: {"storage": {"free": self.free}},
        )

    def remote(self, args, **kwargs):
        self.remote_calls.append(args)
        if args[0] == "sh":
            output = self.batch_output if self.batch_output is not None else self.comparison + "\n"
        else:
            output = self.comparison + "\n" if "version" in args else self.plan
        return subprocess.CompletedProcess(args, 0, output)

    def test_catalog_labels_only_native_newer_versions_with_one_router_command(self):
        self.installed.update({
            "htop": {"version": "0.9-r1"},
            "nano": {"version": "2.0-r1"},
            "curl": {"version": "1.0-r1"},
        })
        self.available.update({
            "nano": {"version": "1.0-r1"},
            "curl": {"version": "1.0-r1"},
        })
        self.batch_output = "<\n>\n"
        self.dashboard.sync()
        status = {pkg["name"]: pkg["update_available"] for pkg in self.dashboard.catalog()["packages"]}
        self.assertEqual(status, {"curl": False, "htop": True, "kernel": False, "nano": False})
        self.assertEqual(len(self.remote_calls), 1)
        self.assertIn("apk version --test", self.remote_calls[0][2])
        self.assertEqual(self.remote_calls[0][-4:], ["0.9-r1", "1.0-r1", "2.0-r1", "1.0-r1"])
        self.dashboard.sync()
        self.assertEqual(len(self.remote_calls), 1)

    def test_catalog_does_not_offer_updates_when_native_comparison_is_incomplete(self):
        self.installed["htop"] = {"version": "0.9-r1"}
        self.batch_output = "unexpected\n"
        self.dashboard.sync()
        htop = next(pkg for pkg in self.dashboard.catalog()["packages"] if pkg["name"] == "htop")
        self.assertFalse(htop["update_available"])

    def test_update_review_reports_failed_comparison_as_retryable(self):
        self.installed["htop"] = {"version": "0.9-r1"}
        self.batch_output = "unexpected\n"
        status, body = self.dashboard.review({"names": ["htop"], "upgrade": True})
        self.assertEqual(status, 503)
        self.assertIn("Refresh", body["message"])
        self.batch_output = ">\n"
        status, body = self.dashboard.review({"names": ["htop"], "upgrade": True})
        self.assertEqual(status, 400)
        self.assertIn("no newer version", body["message"])

    def test_world_metadata_distinguishes_requested_and_supporting_packages(self):
        self.installed.update({
            "htop": {"version": "1.0-r1", "depends": ["libc"]},
            "libc": {"version": "1"},
        })
        self.dashboard.profile = lambda: ["htop"]
        self.dashboard.sync()
        packages = {p["name"]: p for p in self.dashboard.catalog()["packages"]}
        self.assertTrue(packages["htop"]["requested"])
        self.assertFalse(packages["libc"]["requested"])
        self.assertEqual(packages["htop"]["installed_depends"], ["libc"])
        self.dashboard.profile = lambda: (_ for _ in ()).throw(OSError("unavailable"))
        self.dashboard.sync()
        self.assertTrue(all(p["requested"] is None for p in self.dashboard.catalog()["packages"]))

    def test_review_counts_shared_dependencies_once_and_rejects_duplicate_actions(self):
        self.available.update({
            "nano": {"version": "1", "installed-size": 20},
            "libc": {"version": "1", "installed-size": 30},
            "libhelper": {"version": "1", "installed-size": 10},
        })
        self.free = 160
        self.plan = ("(1/4) Installing libc (1)\n(2/4) Installing libhelper (1)\n"
                     "(3/4) Installing htop (1.0-r1)\n(4/4) Installing nano (1)\n")
        status, body = self.dashboard.review({"names": ["htop", "nano"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["size"], 160)
        self.assertEqual({c["name"] for c in body["changes"] if not c["requested"]},
                         {"libc", "libhelper"})
        self.plan += "(5/5) Installing libc (1)\n"
        self.assertEqual(self.dashboard.review({"names": ["htop", "nano"]})[0], 422)

    def test_explicit_engine_switch_both_directions(self):
        for old, new, action in (("1.0.1-r3", "1.0.1-r4", "Upgrading"),
                                  ("1.0.1-r4", "1.0.1-r3", "Downgrading")):
            with self.subTest(action=action):
                self.installed["adguardhome"] = {"version": old}
                self.available["adguardhome"] = {"version": new, "installed-size": 50}
                self.dashboard.engine_switch_pair = (old, new, action)
                self.comparison = "<" if action == "Upgrading" else ">"
                self.plan = f"(1/1) {action} adguardhome ({old} -> {new})\n"
                self.dashboard.sync()
                entry = next(p for p in self.dashboard.catalog()["packages"]
                             if p["name"] == "adguardhome")
                self.assertTrue(entry["engine_switch_available"])
                self.assertFalse(entry["update_available"])
                self.assertEqual(self.dashboard.review({"names": ["adguardhome"], "upgrade": True})[0], 400)
                status, body = self.dashboard.review({"names": ["adguardhome"], "engine_switch": True})
                self.assertEqual(status, 200)
                self.assertTrue(body["engine_switch"])
                self.assertEqual(body["changes"][0]["action"], action)
                self.assertEqual(self.remote_calls[-1][-1], "adguardhome=" + new)
                self.assertIn("--simulate", self.remote_calls[-1])

    def test_engine_switch_recomputed_after_external_inventory_change(self):
        old, new = "1.0.1o-r2", "1.0.1x-r2"
        self.available["adguardhome"] = {"version": new, "installed-size": 50}
        self.installed["adguardhome"] = {"version": new}
        self.dashboard.engine_switch_resolver = lambda inventory: (
            (old, new, "Upgrading")
            if inventory["adguardhome"]["version"] == old else None)
        self.dashboard.sync()
        self.assertFalse(self.dashboard.can_switch_engine())
        self.installed["adguardhome"]["version"] = old
        self.dashboard.sync()
        self.assertTrue(self.dashboard.can_switch_engine())
        self.assertEqual(self.dashboard.review({"names": ["adguardhome"], "upgrade": True})[0], 400)
        self.plan = f"(1/1) Upgrading adguardhome ({old} -> {new})\n"
        self.assertEqual(self.dashboard.review({"names": ["adguardhome"], "engine_switch": True})[0], 200)
        self.installed["adguardhome"]["version"] = new
        self.dashboard.sync()
        self.assertFalse(self.dashboard.can_switch_engine())

    def test_engine_switch_refuses_unrelated_actions_and_wrong_versions(self):
        self.installed["adguardhome"] = {"version": "1.0.1-r4"}
        self.available["adguardhome"] = {"version": "1.0.1-r3", "installed-size": 50}
        self.dashboard.engine_switch_pair = ("1.0.1-r4", "1.0.1-r3", "Downgrading")
        self.comparison = ">"
        for plan in (
            "(1/2) Downgrading adguardhome (1.0.1-r4 -> 1.0.1-r3)\n(2/2) Installing htop (1.0-r1)\n",
            "(1/1) Downgrading adguardhome (1.0.1-r5 -> 1.0.1-r3)\n",
            "(1/1) Downgrading adguardhome (1.0.1-r4 -> 1.0.1-r2)\n",
            "(1/1) Upgrading adguardhome (1.0.1-r4 -> 1.0.1-r3)\n",
        ):
            with self.subTest(plan=plan):
                self.plan = plan
                self.assertEqual(self.dashboard.review({"names": ["adguardhome"], "engine_switch": True})[0], 422)
                self.assertIsNone(self.dashboard.preview)
        self.assertEqual(self.dashboard.review({"names": ["adguardhome", "htop"], "engine_switch": True})[0], 400)
        self.dashboard.engine_switch_pair = None
        self.assertEqual(self.dashboard.review({"names": ["adguardhome"], "engine_switch": True})[0], 400)

    def test_engine_changes_require_explicit_selection(self):
        self.dashboard.explicit_packages = frozenset({"adguardhome"})
        self.available["adguardhome"] = {"version": "1.0.1-r4", "installed-size": 1}
        self.free = 101
        self.plan = "(1/2) Installing htop (1.0-r1)\n(2/2) Installing adguardhome (1.0.1-r4)\n"
        self.assertEqual(self.dashboard.review({"names": ["htop"]})[0], 422)
        self.assertIsNone(self.dashboard.preview)
        self.assertEqual(self.dashboard.review({"names": ["htop", "adguardhome"]})[0], 200)

    def test_rejects_preview_when_package_will_not_fit(self):
        self.free = 99
        status, body = self.dashboard.review({"names": ["htop"]})
        self.assertEqual(status, 422)
        self.assertIn("storage", body["message"])
        self.assertIsNone(self.dashboard.preview)

    def test_rechecks_free_storage_before_install(self):
        status, body = self.dashboard.review({"names": ["htop"]})
        self.assertEqual(status, 200)
        self.free = 50
        status, body = self.dashboard.install({"id": body["id"]})
        self.assertEqual(status, 409)
        self.assertIn("storage", body["message"])
        self.assertTrue(all("--simulate" in call for call in self.remote_calls))

    def test_explicit_upgrade_reviews_a_single_pinned_newer_version(self):
        self.installed["htop"] = {"version": "0.9-r1"}
        self.plan = "(1/1) Upgrading htop (0.9-r1 -> 1.0-r1)\n"
        status, body = self.dashboard.review({"names": ["htop"], "upgrade": True})
        self.assertEqual(status, 200)
        self.assertEqual(body["changes"][0]["action"], "Upgrading")
        self.assertEqual(body["size"], 100)
        self.assertEqual(self.remote_calls[0][-2:], ["0.9-r1", "1.0-r1"])
        self.assertEqual(self.remote_calls[1][-1], "htop=1.0-r1")
        self.assertIn("--simulate", self.remote_calls[1])

    def test_upgrade_rejects_older_feed_version_before_transaction(self):
        self.installed["htop"] = {"version": "2.0-r1"}
        self.comparison = ">"
        status, body = self.dashboard.review({"names": ["htop"], "upgrade": True})
        self.assertEqual(status, 400)
        self.assertIn("newer", body["message"])
        self.assertEqual(len(self.remote_calls), 1)
        self.assertIsNone(self.dashboard.preview)

    def test_upgrade_rejects_a_multi_package_request(self):
        self.installed["htop"] = {"version": "0.9-r1"}
        self.available["nano"] = {"version": "1.0-r1"}
        status, body = self.dashboard.review({"names": ["htop", "nano"], "upgrade": True})
        self.assertEqual(status, 400)
        self.assertEqual(self.remote_calls, [])

    def test_upgrade_rejects_unexpected_rollback_or_removal(self):
        self.installed["htop"] = {"version": "0.9-r1"}
        for action in ("Purging", "Downgrading"):
            with self.subTest(action=action):
                self.plan = f"(1/2) {action} dependency (2.0-r1)\n(2/2) Upgrading htop (0.9-r1 -> 1.0-r1)\n"
                status, body = self.dashboard.review({"names": ["htop"], "upgrade": True})
                self.assertEqual(status, 422)
                self.assertIsNone(self.dashboard.preview)

    def test_install_refuses_unexpected_removals_or_missing_requested_package(self):
        for plan in ("(1/2) Purging dependency (1.0-r1)\n(2/2) Installing htop (1.0-r1)\n",
                     "(1/1) Installing kernel (1.0-r1)\n", "OK: no changes"):
            with self.subTest(plan=plan):
                self.plan = plan
                status, _ = self.dashboard.review({"names": ["htop"]})
                self.assertEqual(status, 422)
                self.assertIsNone(self.dashboard.preview)

    def test_adguard_probe_checks_real_daemon_bindings(self):
        output = ("uci=1\nboot=1\nrunning=1\ncurrent=1\n"
                  "tcp 0 0 127.0.0.1:53 0.0.0.0:* LISTEN 9/AdGuardHome\n"
                  "udp 0 0 ::1:53 :::* 9/AdGuardHome\n"
                  "udp 0 0 192.0.2.1:53 0.0.0.0:* 8/dnsmasq\n")
        state = adguard_state(lambda *a, **k: subprocess.CompletedProcess(a, 0, output))
        self.assertTrue(state["running"])
        self.assertEqual(state["bindings"], {("tcp", "127.0.0.1", 53), ("udp", "::1", 53)})

    def test_adguard_custom_port_and_ambiguous_port(self):
        head = "uci=1\nboot=1\nrunning=1\ncurrent=1\n"
        def pair(port):
            return (f"tcp 0 0 127.0.0.1:{port} 0.0.0.0:* LISTEN 9/AdGuardHome\n"
                    f"udp 0 0 127.0.0.1:{port} 0.0.0.0:* 9/AdGuardHome\n")
        for output, expected in ((head + pair(5353), {("tcp", "127.0.0.1", 5353), ("udp", "127.0.0.1", 5353)}),
                                 (head + pair(5353) + pair(5354), set())):
            state = adguard_state(lambda *a, **k: subprocess.CompletedProcess(a, 0, output))
            self.assertEqual(state["bindings"], expected)

    def test_adguard_health_checks_both_transports_and_preserves_disabled(self):
        state = {"enabled": "1", "boot": True, "running": True, "current": True,
                 "bindings": {("tcp", "::1", 5353), ("udp", "::1", 5353)}}
        with patch("package_transactions.adguard_state", return_value=state), \
             patch("package_transactions.dns_probe", return_value=True) as probe:
            self.assertEqual(adguard_health(self.remote, state), "")
            self.assertEqual({c.args[1] for c in probe.call_args_list}, state["bindings"])
        disabled = {**state, "enabled": "0", "running": False, "current": False, "bindings": set()}
        with patch("package_transactions.adguard_state", return_value=disabled), \
             patch("package_transactions.dns_probe") as probe:
            self.assertEqual(adguard_health(self.remote, disabled), "disabled")
            probe.assert_not_called()

    def test_adguard_health_deadline_limits_each_remote_call(self):
        state = {"enabled": "1", "boot": True, "running": True, "current": True,
                 "bindings": {("tcp", "::1", 53), ("udp", "::1", 53)}}
        clock = [0.]
        def read(*a, timeout):
            self.assertEqual(timeout, 15)
            clock[0] = 30
            return state
        def query(*a, timeout):
            self.assertEqual(timeout, 5)
            clock[0] += timeout
            return False
        with patch("package_transactions.time.monotonic", side_effect=lambda: clock[0]), \
             patch("package_transactions.time.sleep", side_effect=lambda n: clock.__setitem__(0, clock[0] + n)), \
             patch("package_transactions.adguard_state", side_effect=read), \
             patch("package_transactions.dns_probe", side_effect=query) as probe:
            self.assertIn("DNS query failed", adguard_health(self.remote, state))
            self.assertEqual(probe.call_count, 1)
            self.assertEqual(clock[0], 35)

    def test_dns_probe_validates_tcp_frame_and_custom_ipv6_udp_address(self):
        # A real DNS frame: one question and one compressed-name A answer.
        valid = ("002d123481800001000100000000"
                 "076578616d706c65036f72670000010001"
                 "c00c000100010000003c0004c0000201")
        for response, expected in ((valid, True), (valid[:-2], False),
                                   (valid.replace("1234", "1235"), False),
                                   (valid.replace("8180", "8182"), False)):
            self.assertEqual(dns_probe(lambda *a, **k: subprocess.CompletedProcess(a, 0, response),
                                       ("tcp", "::1", 5353), timeout=3), expected)
        def udp(args, **kwargs):
            self.assertEqual(args[-1], "[::1]:5353")
            return subprocess.CompletedProcess(args, 0, "")
        self.assertTrue(dns_probe(udp, ("udp", "::1", 5353), timeout=3))

    def test_dns_probe_accepts_matching_negative_answers_but_not_failures(self):
        question = "076578616d706c65036f72670000010001"
        for flags, expected in (("8183", True), ("8180", True), ("8182", False), ("8185", False)):
            response = "001d1234" + flags + "0001000000000000" + question
            self.assertEqual(dns_probe(lambda *a, **k: subprocess.CompletedProcess(a, 0, response),
                                       ("tcp", "127.0.0.1", 53), timeout=3), expected)
        for output, code, expected in (
                ("** server can't find example.org: NXDOMAIN", 1, True),
                ("** server can't find example.org: SERVFAIL", 1, False),
                ("** server can't find another.example: NXDOMAIN", 1, False),
                ("connection timed out", 1, False),
                ("** server can't find example.org: NXDOMAIN", 124, False)):
            self.assertEqual(dns_probe(lambda *a, **k: subprocess.CompletedProcess(a, code, output, ""),
                                       ("udp", "127.0.0.1", 53), timeout=3), expected)

    def test_dns_probe_rejects_malformed_resource_record_framing(self):
        question = bytes.fromhex("076578616d706c65036f72670000010001")
        answer = bytes.fromhex("c00c000100010000003c0004c0000201")
        soa = bytes.fromhex("c00c000600010000003c0018c00cc00c" + "00000001" * 5)
        cases = (
            (0, 1, 0, answer, True),
            (0, 1, 0, bytes(16), False),
            (0, 1, 0, answer[:-1], False),
            (0, 1, 0, answer + b"extra", False),
            (0, 1, 0, bytes.fromhex("c01d") + answer[2:], False),
            (0, 1, 0, bytes.fromhex("c00c000100010000003c0003c00002"), False),
            (3, 0, 1, soa, True),
            (3, 0, 1, soa[:-1], False),
            (0, 65535, 0, answer, False),
        )
        for rcode, answers, authority, records, expected in cases:
            with self.subTest(rcode=rcode, answers=answers, records=records.hex()):
                message = (bytes.fromhex("123481") + bytes([0x80 | rcode]) +
                           b"\x00\x01" + answers.to_bytes(2, "big") +
                           authority.to_bytes(2, "big") + b"\x00\x00" + question + records)
                frame = (len(message).to_bytes(2, "big") + message).hex()
                self.assertEqual(dns_probe(lambda *a, **k: subprocess.CompletedProcess(a, 0, frame),
                                           ("tcp", "127.0.0.1", 53), timeout=3), expected)

    def test_adguard_runtime_failure_is_not_package_success(self):
        old, new = "1.0.1x-r2", "1.0.1x-r3"
        self.installed["adguardhome"] = {"version": old}
        self.available["adguardhome"] = {"version": new, "installed-size": 10}
        self.plan = f"(1/1) Upgrading adguardhome ({old} -> {new})\n"
        status, preview = self.dashboard.review({"names": ["adguardhome"], "upgrade": True})
        self.assertEqual(status, 200)
        original = self.remote
        def remote(args, **kwargs):
            if "on_output" in kwargs:
                kwargs["on_output"](self.plan)
                self.installed["adguardhome"] = {"version": new}
                return 0
            return original(args, **kwargs)
        self.dashboard.remote = remote
        with patch("package_transactions.adguard_state", return_value={}), \
             patch("package_transactions.adguard_health", return_value="DNS query failed"), \
             patch("package_transactions.Thread", side_effect=lambda target, args, daemon:
                   SimpleNamespace(start=lambda: target(*args))):
            status, job = self.dashboard.install({"id": preview["id"]})
        self.assertEqual(status, 202)
        self.assertFalse(job["success"])
        self.assertEqual(job["message"], "APK changed, but DNS runtime verification failed: DNS query failed")
        self.assertEqual(job["apk_exit"], 0)

    def test_firmware_identity_change_blocks_review(self):
        self.dashboard.verify_identity = lambda: False
        with self.assertRaisesRegex(RuntimeError, "firmware changed"):
            self.dashboard.review({"names": ["htop"]})
        self.assertFalse(self.dashboard.connected)
        self.assertEqual(self.remote_calls, [])

    def test_unreviewed_inventory_change_is_not_success(self):
        status, preview = self.dashboard.review({"names": ["htop"]})
        self.assertEqual(status, 200)
        def remote(args, **kwargs):
            if "on_output" in kwargs:
                kwargs["on_output"](self.plan)
                self.installed = {**self.installed, "htop": {"version": "1.0-r1"},
                                  "unexpected": {"version": "1"}}
                return 0
            return self.remote(args, **kwargs)
        self.dashboard.remote = remote
        with patch("package_transactions.Thread", side_effect=lambda target, args, daemon:
                   SimpleNamespace(start=lambda: target(*args))):
            status, job = self.dashboard.install({"id": preview["id"]})
        self.assertEqual(status, 202)
        self.assertFalse(job["success"])

    def test_lost_apk_exit_cannot_be_cleared_by_inventory_refresh(self):
        status, preview = self.dashboard.review({"names": ["htop"]})
        self.assertEqual(status, 200)
        original = self.remote
        def remote(args, **kwargs):
            if "on_output" in kwargs:
                kwargs["on_output"](self.plan)
                self.installed = {**self.installed, "htop": {"version": "1.0-r1"}}
                return 255
            return original(args, **kwargs)
        self.dashboard.remote = remote
        with patch("package_transactions.Thread", side_effect=lambda target, args, daemon:
                   SimpleNamespace(start=lambda: target(*args))):
            status, job = self.dashboard.install({"id": preview["id"]})
        self.assertEqual(status, 202)
        self.assertEqual(job["state"], "unverified")
        self.assertIsNone(job["success"])
        status, catalog = self.dashboard.refresh_catalog()
        self.assertEqual(status, 200)
        self.assertEqual(catalog["job"]["state"], "unverified")
        self.assertEqual(self.dashboard.review({"names": ["htop"]})[0], 409)

    def test_successful_apk_is_unverified_until_inventory_can_be_read(self):
        status, preview = self.dashboard.review({"names": ["htop"]})
        self.assertEqual(status, 200)
        current = {"kernel": self.installed["kernel"], "htop": {"version": "1.0-r1"}}
        installed_calls = []

        def inventory():
            if not installed_calls:
                return self.installed
            if len(installed_calls) == 1:
                raise subprocess.TimeoutExpired("ssh", 90)
            return current

        def remote(args, **kwargs):
            if "on_output" in kwargs:
                installed_calls.append(args)
                kwargs["on_output"](self.plan)
                return 0
            return self.remote(args, **kwargs)

        self.dashboard.refresh = inventory
        self.dashboard.remote = remote
        with patch("package_transactions.Thread", side_effect=lambda target, args, daemon:
                   SimpleNamespace(start=lambda: target(*args))):
            status, job = self.dashboard.install({"id": preview["id"]})
        self.assertEqual(status, 202)
        self.assertEqual(job["preview_id"], preview["id"])
        self.assertEqual(job["apk_exit"], 0)
        self.assertEqual(job["state"], "unverified")
        self.assertIsNone(job["success"])

        self.dashboard.refresh = lambda: current
        status, catalog = self.dashboard.refresh_catalog()
        self.assertEqual(status, 200)
        self.assertEqual(catalog["job"]["state"], "finished")
        self.assertTrue(catalog["job"]["success"])
        self.assertEqual(len(installed_calls), 1)

    def test_plan_expiration_rejects_execution(self):
        status, plan = self.dashboard.review({"names": ["htop"]})
        self.assertEqual(status, 200)
        self.dashboard.preview["expires"] = 0
        self.assertEqual(self.dashboard.install({"id": plan["id"]})[0], 409)
        self.assertEqual(len(self.remote_calls), 1)

    def test_duplicate_submission_and_truncated_log(self):
        status, plan = self.dashboard.review({"names": ["htop"]})
        self.assertEqual(status, 200)
        calls = []
        original = self.remote
        def remote(args, **kwargs):
            if "on_output" in kwargs:
                calls.append(args)
                kwargs["on_output"]("(1/1) Installing ")
                kwargs["on_output"]("htop (1.0-r1)\n")
                kwargs["on_output"]("x" * 270000 + "\n")
                self.installed["htop"] = {"version": "1.0-r1"}
                return 0
            return original(args, **kwargs)
        self.dashboard.remote = remote
        with patch("package_transactions.Thread", side_effect=lambda target, args, daemon:
                   SimpleNamespace(start=lambda: target(*args))):
            status, job = self.dashboard.install({"id": plan["id"]})
        self.assertEqual(status, 202)
        self.assertTrue(job["success"])
        self.assertNotIn("Installing", job["output"])
        status, duplicate = self.dashboard.install({"id": plan["id"]})
        self.assertEqual(status, 200)
        self.assertEqual(job["id"], duplicate["id"])
        self.assertEqual(len(calls), 1)

    def test_failed_sync_preserves_catalog_snapshot(self):
        self.installed["htop"] = {"version": "1.0-r1"}
        self.dashboard.resources = lambda: (_ for _ in ()).throw(OSError("lost"))
        with self.assertRaises(OSError):
            self.dashboard.sync()
        catalog = self.dashboard.catalog()
        self.assertFalse(catalog["connected"])
        self.assertIsNone(next(p for p in catalog["packages"] if p["name"] == "htop")["installed"])


if __name__ == "__main__":
    unittest.main()
