"""Installer receipt, profile, and localhost transport regression tests."""

from contextlib import contextmanager
from functools import partial
from hashlib import sha256
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import subprocess
import signal
import os
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("install_packages", SCRIPTS / "install-packages.py")
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)
from package_dashboard import RequestHandler
from package_transactions import PackageSession
from release_feed import RouterIdentity


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.identity = RouterIdentity("jiorouter,ax6000-jidu6111", "qualcommbe/ipq95xx",
                                       "aarch64_cortex-a53", "6.18.65~" + "a" * 32 + "-r1",
                                       frozenset({"b" * 64}), "c" * 40, "d" * 32, "dual-band")

    def test_terminal_rejects_unsafe_or_oversized_plan_before_confirmation(self):
        available = {"htop": {"version": "1.0-r1", "installed-size": 100}}
        for plan in ("(1/2) Installing htop (1.0-r1)\n(2/2) Purging dependency (1.0-r1)\n",
                     "(1/1) Installing htop (1.0-r1)\n"):
            with self.subTest(plan=plan), patch("builtins.input", side_effect=["1", "q"]) as user_input, \
                 patch.object(INSTALLER, "remote", return_value=subprocess.CompletedProcess([], 0, plan)) as remote, \
                 patch.object(INSTALLER, "packages", return_value={}), \
                 patch.object(INSTALLER, "resources", return_value={"storage": {"free": 50}}):
                INSTALLER.package_menu([], ["apk"], {}, available)
                self.assertEqual(user_input.call_count, 2)
                self.assertEqual(remote.call_count, 1)
                self.assertIn("--simulate", remote.call_args.args[1])

    def test_resource_metrics_use_one_read_only_command(self):
        report = '{"memory":{"available":123}}\n--JIDU-DF:0--\nFilesystem 1024-blocks Used Available Capacity Mounted on\n/dev/test 100 40 60 40% /overlay\n\n--JIDU-END:0--\n'
        with patch.object(INSTALLER, "remote", return_value=subprocess.CompletedProcess([], 0, report)) as remote:
            self.assertEqual(INSTALLER.resources([]), {
                "memory": {"available": 123}, "storage": {"total": 102400, "free": 61440}})
            self.assertEqual(remote.call_count, 1)

    def test_resource_probes_preserve_independent_successes(self):
        df = "Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/test 100 40 60 40% /overlay\n"
        memory = '{"memory":{"available":123}}'
        for report, expected in (
            ("\n--JIDU-DF:1--\n" + df + "\n--JIDU-END:0--\n",
             {"storage": {"total": 102400, "free": 61440}}),
            (memory + "\n--JIDU-DF:0--\n\n--JIDU-END:1--\n",
             {"memory": {"available": 123}}),
            ("invalid\n--JIDU-DF:0--\n" + df + "\n--JIDU-END:0--\n",
             {"storage": {"total": 102400, "free": 61440}}),
        ):
            with self.subTest(report=report), patch.object(INSTALLER, "remote", return_value=subprocess.CompletedProcess([], 0, report)) as remote:
                self.assertEqual(INSTALLER.resources([]), expected)
                self.assertEqual(remote.call_count, 1)

    def test_terminal_defers_repeated_interrupts_during_admission_and_wait(self):
        from unittest.mock import Mock
        engine = Mock()
        engine.installed = {}
        engine.review.return_value = (200, {"id": "plan", "output": "review"})
        def admit(payload):
            os.kill(os.getpid(), signal.SIGINT)
            return 202, {}
        engine.install.side_effect = admit
        engine.job_status.return_value = {"output": "done", "message": "verified", "state": "finished"}
        engine.busy.side_effect = [True, True, False]
        previous = signal.getsignal(signal.SIGINT)
        with patch.object(INSTALLER, "PackageSession", return_value=engine), \
             patch("builtins.input", side_effect=["1", "y"]), \
             patch("time.sleep", side_effect=lambda _: os.kill(os.getpid(), signal.SIGINT)):
            INSTALLER.package_menu([], ["apk"], {}, {"htop": {"version": "1"}})
        self.assertEqual(engine.busy.call_count, 3)
        self.assertIs(signal.getsignal(signal.SIGINT), previous)

    def test_browser_defers_repeated_interrupts_until_job_finishes(self):
        from threading import Lock
        from unittest.mock import Mock
        from package_dashboard import DashboardServer, serve_dashboard
        engine = Mock(lock=Lock())
        engine.busy.side_effect = [True, True, True, False]
        previous = signal.getsignal(signal.SIGINT)

        def serving(server):
            os.kill(os.getpid(), signal.SIGINT)
            server.service_actions()

        with patch.object(DashboardServer, "serve_forever", serving), \
             patch("time.sleep", side_effect=lambda _: os.kill(os.getpid(), signal.SIGINT)):
            with self.assertRaises(KeyboardInterrupt):
                serve_dashboard(engine, launch_browser=False)
        self.assertTrue(engine.closing)
        self.assertEqual(engine.busy.call_count, 4)
        self.assertIs(signal.getsignal(signal.SIGINT), previous)

    def test_profile_uses_names_not_old_version_pins(self):
        world = "luci\nhtop=1.0-r1\nhtop=2.0-r1\nluci-app-sqm@local\nkernel=old\n!blocked\n"
        self.assertEqual(INSTALLER.world_profile(world), ["htop", "luci", "luci-app-sqm"])

    def test_supplement_checks_exact_identity_and_all_asset_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "feed"
            source.mkdir()
            (source / "packages.adb").write_bytes(b"index")
            (source / "htop-1.0-r1.apk").write_bytes(b"package")
            build = {
                "board": self.identity.board, "target": self.identity.target,
                "architecture": self.identity.architecture, "kernel": self.identity.kernel,
                "build_id": self.identity.build_id, "source_commit": self.identity.source,
                "key_sha256": "b" * 64,
            }
            receipt = {"build": build, "assets": {
                path.name: sha256(path.read_bytes()).hexdigest() for path in source.iterdir()
            }}
            metadata = source / "firmware.json"
            metadata.write_text(json.dumps(receipt))
            target = INSTALLER.snapshot_supplement(source, root / "verified", self.identity)
            self.assertEqual((target / "htop-1.0-r1.apk").read_bytes(), b"package")
            build["build_id"] = "e" * 32
            metadata.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "installed firmware identity"):
                INSTALLER.snapshot_supplement(source, root / "wrong", self.identity)
            build["build_id"] = self.identity.build_id
            metadata.write_text(json.dumps(receipt))
            (source / "htop-1.0-r1.apk").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "assets differ"):
                INSTALLER.snapshot_supplement(source, root / "modified", self.identity)

    def test_adguard_profile_discovery_requires_install_receipt_and_explicit_experimental(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            opt = root / self.identity.build_id / "adguardhome" / "1.0.1o-r6"
            exp = root / self.identity.build_id / "adguardhome" / "1.0.1x-r6"
            for path in (opt, exp):
                path.mkdir(parents=True)
                (path / "qualification.json").write_text("{}")
            self.assertIsNone(INSTALLER.adguard_profile_feed(self.identity, state_root=root))
            with self.assertRaisesRegex(ValueError, "No installable signed"):
                INSTALLER.adguard_profile_feed(self.identity, "experimental", state_root=root)
            (exp / "firmware.json").write_text("{}")
            with patch.object(sys.stdin, "isatty", return_value=False):
                self.assertIsNone(INSTALLER.adguard_profile_feed(self.identity, state_root=root))
            (opt / "firmware.json").write_text("{}")
            with patch.object(sys.stdin, "isatty", return_value=False):
                self.assertEqual(INSTALLER.adguard_profile_feed(self.identity, state_root=root),
                                 ("optimized", opt))
            with patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value="2"):
                self.assertEqual(INSTALLER.adguard_profile_feed(self.identity, state_root=root),
                                 ("experimental", exp))
            self.assertIsNone(INSTALLER.adguard_profile_feed(self.identity, "none", state_root=root))
            with self.assertRaisesRegex(ValueError, "explicit"):
                INSTALLER.adguard_profile_feed(self.identity, explicit=exp, state_root=root)

    def test_canonical_experimental_prevents_automatic_optimized_override(self):
        with tempfile.TemporaryDirectory() as directory:
            feed = Path(directory)
            (feed/"adguardhome-1.0.1x-r6.apk").touch()
            with patch.object(INSTALLER, "adguard_profile_feed") as select:
                for choice in ("auto", "none", "experimental"):
                    self.assertIsNone(INSTALLER.select_adguard_source(self.identity, feed, choice))
                select.assert_not_called()
                INSTALLER.select_adguard_source(self.identity, feed, "optimized")
                select.assert_called_once_with(self.identity, "optimized", None)
            (feed/"adguardhome-1.0.1o-r6.apk").touch()
            with self.assertRaisesRegex(ValueError, "conflicting"):
                INSTALLER.canonical_adguard_profile(feed)

    def test_canonical_experimental_and_explicit_optimized_alternative(self):
        identity = self.identity
        kernel = {"version":identity.kernel,"arch":identity.architecture}
        exp = {"version":"1.0.1x-r6","arch":identity.architecture}
        opt = {"version":"1.0.1o-r6","arch":identity.architecture}
        installed = {"kernel":kernel,"adguardhome":exp}
        @contextmanager
        def served(_):
            yield 12345
        for alternative in (False,True):
            with patch.object(INSTALLER,"served_feed",side_effect=served), \
                 patch.object(INSTALLER.subprocess,"check_output",return_value="12345"), \
                 patch.object(INSTALLER,"packages",side_effect=(
                     [{"kernel":kernel,"adguardhome":exp},{"adguardhome":opt},{"kernel":kernel,"adguardhome":exp}]
                     if alternative else [{"kernel":kernel,"adguardhome":exp}])), \
                 patch.object(INSTALLER,"package_menu") as menu:
                INSTALLER.install_with_feed([],[],"router","router",Path("/base"),"signed",
                    identity,installed,terminal=True,launch_browser=False,
                    adguard_profile="optimized" if alternative else None,
                    adguard_feed=Path("/alternative") if alternative else None)
                self.assertEqual(menu.call_args.args[3]["adguardhome"], opt if alternative else exp)
                self.assertEqual(menu.call_args.kwargs["engine_switch_pair"],
                    ("1.0.1x-r6","1.0.1o-r6","Downgrading") if alternative else None)

    def test_adguard_empty_state_home_uses_home_default(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            opt = home / ".local/state/jidu6111/supplements" / self.identity.build_id / "adguardhome" / "1.0.1o-r6"
            opt.mkdir(parents=True)
            (opt / "firmware.json").write_text("{}")
            with patch.dict(os.environ, {"XDG_STATE_HOME": ""}), patch.object(Path, "home", return_value=home):
                self.assertEqual(INSTALLER.adguard_profile_feed(self.identity, "optimized"), ("optimized", opt))

    def test_adguard_profile_catalog_matches_only_one_exact_daemon(self):
        opt = {"adguardhome": {"version": "1.0.1o-r6"}}
        exp = {"adguardhome": {"version": "1.0.1x-r6"}}
        INSTALLER.validate_adguard_profile(opt, "optimized")
        INSTALLER.validate_adguard_profile(exp, "experimental")
        for catalog, profile in ((opt, "experimental"), (exp, "optimized"),
                                 ({**exp, "other": {"version": "1"}}, "experimental")):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                INSTALLER.validate_adguard_profile(catalog, profile)

    def test_adguard_engine_switch_from_current_and_historical_versions(self):
        for installed, profile, expected in (
            ("1.0.1-r3", "experimental", ("1.0.1-r3", "1.0.1x-r6", "Upgrading")),
            ("1.0.1-r4", "optimized", ("1.0.1-r4", "1.0.1o-r6", "Upgrading")),
            ("1.0.1-r5", "experimental", ("1.0.1-r5", "1.0.1x-r6", "Upgrading")),
            ("1.0.1-r6", "optimized", ("1.0.1-r6", "1.0.1o-r6", "Upgrading")),
            ("1.0.1-r7", "optimized", ("1.0.1-r7", "1.0.1o-r6", "Upgrading")),
            ("1.0.1o-r1", "experimental", ("1.0.1o-r1", "1.0.1x-r6", "Upgrading")),
            ("1.0.1x-r1", "optimized", ("1.0.1x-r1", "1.0.1o-r6", "Downgrading")),
            ("1.0.1x-r1", "experimental", None),
            ("1.0.1o-r1", "optimized", None),
            ("1.0.1o-r3", "experimental", ("1.0.1o-r3", "1.0.1x-r6", "Upgrading")),
            ("1.0.1x-r3", "optimized", ("1.0.1x-r3", "1.0.1o-r6", "Downgrading")),
            ("1.0.1-r3", "optimized", None),
            ("1.0.1-r4", "experimental", None),
            ("1.0.1-r5", "optimized", None),
            ("1.0.1-r6", "experimental", None),
            ("1.0.1-r7", "experimental", None),
            ("1.0.1o-r3", "optimized", None),
            ("1.0.1x-r3", "experimental", None),
            ("1.0.1o-r2", "experimental", ("1.0.1o-r2", "1.0.1x-r6", "Upgrading")),
            ("1.0.1x-r2", "optimized", ("1.0.1x-r2", "1.0.1o-r6", "Downgrading")),
            ("1.0.1o-r4", "experimental", ("1.0.1o-r4", "1.0.1x-r6", "Upgrading")),
            ("1.0.1x-r4", "optimized", ("1.0.1x-r4", "1.0.1o-r6", "Downgrading")),
            ("1.0.1o-r5", "experimental", ("1.0.1o-r5", "1.0.1x-r6", "Upgrading")),
            ("1.0.1x-r5", "optimized", ("1.0.1x-r5", "1.0.1o-r6", "Downgrading")),
            ("1.0.1x-r99", "optimized", None),
            ("1.0.0-r4", "optimized", None),
        ):
            with self.subTest(installed=installed, profile=profile):
                self.assertEqual(INSTALLER.adguard_engine_switch_pair(installed, profile), expected)

    def test_supplement_requires_kernel_compatible_packages(self):
        module = {"arch": self.identity.architecture, "depends": ["kernel=" + self.identity.kernel]}
        INSTALLER.validate_supplement_catalog({"kmod-demo": module}, self.identity)
        for catalog in ({}, {"kernel": module}, {"kmod-demo": {**module, "depends": ["kernel=other"]}},
                        {"demo": {"arch": "x86_64"}}):
            with self.subTest(catalog=catalog), self.assertRaises(ValueError):
                INSTALLER.validate_supplement_catalog(catalog, self.identity)

    def test_feed_server_serves_only_apk_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "packages.adb").write_bytes(b"index")
            (root / "secret.txt").write_bytes(b"not an asset")
            with INSTALLER.served_feed(root) as port:
                with urlopen(f"http://127.0.0.1:{port}/packages.adb") as response:
                    self.assertEqual(response.read(), b"index")
                with self.assertRaises(HTTPError) as error:
                    urlopen(f"http://127.0.0.1:{port}/secret.txt")
                self.assertEqual(error.exception.code, 404)

    def test_authenticated_profile_and_catalog_http(self):
        installed = {"kernel": {"version": self.identity.kernel}}
        available = {"htop": {"version": "1.0-r1", "installed-size": 100}}
        remote = lambda *args, **kwargs: subprocess.CompletedProcess([], 0, "")
        dashboard = PackageSession("192.0.2.1", self.identity.kernel, installed, available, {},
                              remote, ["apk"], lambda: installed, lambda: {},
                              profile=lambda: ["luci", "htop"])
        handler = partial(RequestHandler, dashboard=dashboard, token="test-token")
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + "/api/catalog")
                self.assertEqual(error.exception.code, 403)
                with urlopen(Request(base + "/api/catalog", headers={"Authorization": "Bearer test-token"})) as response:
                    self.assertEqual(json.load(response)["kernel"], self.identity.kernel)
                with urlopen(Request(base + "/api/profile", data=b"{}", headers={
                    "Authorization": "Bearer test-token", "Content-Type": "application/json"
                })) as response:
                    self.assertEqual(json.load(response)["names"], ["htop", "luci"])
                for action, payload in (("install", {"id": []}), ("refresh", {"extra": True}),
                                        ("preview", {"names": ["htop"], "updates": ["htop"]})):
                    with self.subTest(action=action), self.assertRaises(HTTPError) as error:
                        urlopen(Request(base + "/api/" + action, data=json.dumps(payload).encode(),
                                        headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"}))
                    self.assertEqual(error.exception.code, 400)
                    error.exception.close()
                with urlopen(base + "/catalog.js") as response:
                    self.assertIn(b"filterPackages", response.read())

            finally:
                server.shutdown()
                worker.join()
