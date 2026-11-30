"""Loopback-only synthetic router for browser tests. Never contacts a router."""
import os
import subprocess
import sys
from functools import partial
from pathlib import Path
from http.server import ThreadingHTTPServer
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package_dashboard import RequestHandler
from package_transactions import PackageSession
import package_transactions

if os.environ.get("FAST_TRANSACTION") == "1":
    # Force completion before the HTTP install response to exercise reconciliation.
    class ImmediateWorker:
        def __init__(self, target, args, daemon):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    package_transactions.Thread = ImmediateWorker

installed = {"kernel": {"version": "6.18.65~fixture-r1"}, "htop": {"version": "1.0-r1"}}
available = {
    "luci-app-sqm": {"version": "1.7-r1", "description": "Smart queue management", "installed-size": 100000, "depends": ["tc-full"]},
    "tc-full": {"version": "1.0-r1", "installed-size": 20000, "depends": ["fixture-034"]},
    "htop": {"version": "2.0-r1", "installed-size": 120000},
    "luci-app-nicx-telemetry": {"version": "1.0-r1", "installed-size": 50000},
    "luci-app-nlbwmon": {"version": "1.0-r1", "installed-size": 60000},
    "luci-proto-wireguard": {"version": "1.0-r1", "installed-size": 30000},
    **{f"fixture-{i:03}": {"version": "1.0-r1", "installed-size": 1024*i, "description": "Synthetic test package"} for i in range(35)},
}
available["fixture-001"]["depends"] = ["fixture-034"]
requested = {"htop"}

def remote(args, **kwargs):
    if args[0] == "sh":
        return subprocess.CompletedProcess(args, 0, "<\n")
    names = [arg.split("=",1)[0] for arg in args[args.index("--")+1:]]
    roots = list(names)
    for name in names:
        for dep in available[name].get("depends", []):
            if dep not in names and dep not in installed:
                names.append(dep)
    lines = []
    for i, name in enumerate(names,1):
        version = available[name]["version"]
        detail = f"{installed[name]['version']} -> {version}" if name in installed else version
        lines.append(f"({i}/{len(names)}) {'Upgrading' if name in installed else 'Installing'} {name} ({detail})\n")
    output = "".join(lines)
    if "on_output" in kwargs:
        for line in lines:
            kwargs["on_output"](line)
            time.sleep(.15 if os.environ.get("FAST_TRANSACTION") == "1" else .75)
        for name in names:
            installed[name] = {"version": available[name]["version"]}
        requested.update(roots)
        return 0
    return subprocess.CompletedProcess(args,0,output)

engine = PackageSession("192.0.2.1", installed["kernel"]["version"], installed, available,
                   {"luci-app-sqm": "SQM with CAKE", "htop": "Process monitor", "luci-app-nicx-telemetry": "Nicx Router Monitor"},
                   remote, ["apk"], lambda: installed,
                   lambda: {"storage":{"total":128*1024**2,"free":80*1024**2},"memory":{"available":144*1024**2}},
                   feed_label="Development v1.0.0-dev.1", profile=lambda: sorted(requested),
                   identity={"board":"jiorouter,ax6000-jidu6111","target":"qualcommbe/ipq95xx","architecture":"aarch64_cortex-a53","build_id":"synthetic-test","radio":"dual-band"})
with ThreadingHTTPServer(("127.0.0.1",0),partial(RequestHandler,dashboard=engine,token="a"*32)) as server:
    print(f"http://127.0.0.1:{server.server_port}/#{'a'*32}",flush=True)
    server.serve_forever()
