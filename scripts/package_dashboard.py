"""Serve the package dashboard over a private, local browser session."""

from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
from threading import Thread
import time
import webbrowser


ASSETS = Path(__file__).with_name("package-dashboard")
PAGES = {
    "/": ("index.html", "text/html"),
    "/dashboard.css": ("dashboard.css", "text/css"),
    "/dashboard.js": ("dashboard.js", "text/javascript"),
    "/api.js": ("api.js", "text/javascript"),
    "/catalog.js": ("catalog.js", "text/javascript"),
}


class RequestHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, dashboard, token, **kwargs):
        self.dashboard = dashboard
        self.token = token
        super().__init__(*args, **kwargs)

    timeout = 15

    def log_message(self, fmt, *args):
        pass

    def respond(self, status, data, mime):
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_response(self, status, data):
        self.respond(status, json.dumps(data).encode(), "application/json")

    def local_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def authorize(self):
        auth = self.headers.get("Authorization", "").encode("latin-1")
        if self.local_host() and secrets.compare_digest(auth, f"Bearer {self.token}".encode()):
            return True
        self.json_response(403, {"message": "Open the dashboard link printed in WSL."})
        return False

    def do_GET(self):
        page = PAGES.get(self.path)
        if page and self.local_host():
            name, mime = page
            self.respond(200, (ASSETS / name).read_bytes(), mime)
        elif self.path == "/api/catalog":
            if self.authorize():
                self.json_response(200, self.dashboard.catalog())
        elif self.path == "/api/job":
            if self.authorize():
                self.json_response(200, self.dashboard.job_status())
        elif self.path.startswith("/api/job/"):
            if self.authorize():
                job = self.dashboard.find_job(self.path.removeprefix("/api/job/"))
                self.json_response(200, job) if job else self.json_response(404, {"message": "Transaction not found."})
        else:
            self.json_response(404, {"message": "Page not found."})

    def do_POST(self):
        if not self.authorize():
            return
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError()
            length = int(lengths[0])
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 32768:
                raise ValueError()
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError()
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError()
        except (ValueError, TimeoutError, OSError):
            self.json_response(400, {"message": "Invalid request."})
            return

        schemas = {"/api/preview": {"names", "upgrade", "engine_switch"}, "/api/install": {"id"},
                   "/api/profile": set(), "/api/refresh": set(), "/api/close": set()}
        if self.path not in schemas:
            self.json_response(404, {"message": "Action not found."})
            return
        if set(payload) - schemas[self.path] or (self.path == "/api/install" and not isinstance(payload.get("id"), str)):
            self.json_response(400, {"message": "Invalid request fields."})
            return
        dashboard = self.dashboard
        if not dashboard.lock.acquire(blocking=False):
            self.json_response(409, {"message": "Another operation is in progress."})
            return
        try:
            if dashboard.closing:
                self.json_response(409, {"message": "The installer is closing."})
            elif dashboard.busy() and self.path != "/api/install":
                self.json_response(409, {"message": "An installation is running. Wait for it to finish."})
            elif self.path == "/api/preview":
                self.json_response(*dashboard.review(payload))
            elif self.path == "/api/install":
                self.json_response(*dashboard.install(payload))
            elif self.path == "/api/profile":
                dashboard.sync()
                if dashboard.requested is None:
                    self.json_response(409, {"message": "Package profile export is unavailable."})
                else:
                    self.json_response(200, {"names": sorted(dashboard.requested)})
            elif self.path == "/api/refresh":
                self.json_response(*dashboard.refresh_catalog())
            elif self.path == "/api/close":
                dashboard.closing = True
                self.json_response(200, {"message": "Session closed."})
                Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self.json_response(404, {"message": "Action not found."})
        except RuntimeError as error:
            self.json_response(409, {"message": str(error)})
        except (OSError, ValueError, subprocess.SubprocessError):
            dashboard.connected = False
            self.json_response(503, {"message": "The router could not be reached. Check the WSL terminal and try Refresh."})
        finally:
            dashboard.lock.release()


def open_dashboard(url):
    opener = shutil.which("wslview") or shutil.which("explorer.exe")
    try:
        if opener:
            subprocess.Popen([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            webbrowser.open(url)
    except (OSError, webbrowser.Error):
        pass


class DashboardServer(ThreadingHTTPServer):
    interrupted = False

    def service_actions(self):
        # Observe the interrupt at a safe point in the serving loop, rather
        # than raising asynchronously during request admission or cleanup.
        if self.interrupted:
            raise KeyboardInterrupt


def serve_dashboard(dashboard, *, launch_browser):
    token = secrets.token_urlsafe(24)
    handler = partial(RequestHandler, dashboard=dashboard, token=token)
    with DashboardServer(("127.0.0.1", 0), handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/#{token}"
        print(f"\nOpen the package dashboard: {url}", flush=True)
        print("Keep this terminal open while installing packages.", flush=True)
        if launch_browser:
            Thread(target=open_dashboard, args=(url,), daemon=True).start()
        previous = signal.signal(signal.SIGINT, lambda *_: setattr(server, "interrupted", True))
        try:
            try:
                server.serve_forever()
            finally:
                with dashboard.lock:
                    dashboard.closing = True
                # Also wait for installs admitted just before Ctrl+C. Repeated
                # interrupts only set the flag until the admitted job finishes.
                if dashboard.busy():
                    print("Finishing the active installation before closing…", flush=True)
                while dashboard.busy():
                    time.sleep(0.25)
            if server.interrupted:
                raise KeyboardInterrupt
        finally:
            signal.signal(signal.SIGINT, previous)
