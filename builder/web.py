"""Loopback-only UI; passes private configuration to WSL through stdin."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import webbrowser

from .config import ConfigError, validate
from . import components as component_bundle
from . import defaults

REPO = Path(__file__).resolve().parent.parent
BASE = json.loads((REPO / "base-image.json").read_text())


def linux_path(path):
    path = str(Path(path).resolve())
    if os.name != "nt":
        return path
    result = subprocess.run(["wsl.exe", "-d", "Ubuntu-24.04", "--exec", "wslpath", "-u", path],
                            check=True, capture_output=True, text=True, encoding="utf-8")
    return result.stdout.strip()


class Application:
    def __init__(self, remote_enabled=True):
        self.remote_enabled = remote_enabled
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.state = {"status": "idle", "percent": 0, "message": "Bereit"}
        self.cancel_file = None
        self.picking_image = False

    def start(self, payload):
        allowed = {"image", "ssid", "devices", "keyboard_layout", "fan", "remote", "hostname"}
        if not isinstance(payload, dict) or set(payload) - allowed:
            raise ConfigError("Ungültige Imagebau-Anfrage.")
        selected = defaults.selections(include_fan="fan" in payload)
        components = component_bundle.load_selected(selected)
        config = {"components": [dict(id=item.id, version=item.version, sha256=item.sha256,
                                     archive=str(Path(item.archive).resolve())) for item in selected],
                  "ssid": payload.get("ssid"), "devices": payload.get("devices")}
        if "keyboard_layout" in payload:
            config["keyboard_layout"] = payload["keyboard_layout"]
        if "hostname" in payload:
            config["hostname"] = payload["hostname"]
        if "fan" in payload:
            config["fan"] = payload["fan"]
        if self.remote_enabled:
            config["remote"] = payload.get("remote")
        elif "remote" in payload:
            raise ConfigError("Dieser Builder erstellt ausschließlich das Steuer-WLAN.")
        validate(config)
        image = Path(payload.get("image", ""))
        if not image.is_file():
            raise ConfigError("Vorhandene Kali-Imagedatei auswählen.")
        packages = defaults.cached_packages(BASE["sha256"], components, include_remote=self.remote_enabled)
        with self.lock:
            if self.state["status"] == "running" or self.picking_image:
                raise ConfigError("Laufenden Imagebau oder Dateiauswahl zuerst abschließen.")
            output = REPO / "dist" / (time.strftime("build-%Y%m%d-%H%M%S-") + secrets.token_hex(3))
            output.mkdir(parents=True)
            self.cancel_file = output / "cancel.request"
            self.state = {"status": "running", "percent": 0, "message": "Bauumgebung starten",
                          "operation": "image"}
            threading.Thread(target=self.worker, args=(image, output, config, packages), daemon=True).start()

    def pick_image(self, initial, kind="image", language="de"):
        if not isinstance(initial, str):
            raise ConfigError("Ungültiger Dateipfad.")
        if kind != "image":
            raise ConfigError("Ungültige Dateiauswahl.")
        if language not in ("de", "en"):
            raise ConfigError("Ungültige Sprache.")
        with self.lock:
            if self.state["status"] == "running" or self.picking_image:
                raise ConfigError("Laufenden Imagebau oder Dateiauswahl zuerst abschließen.")
            self.picking_image = True
        try:
            # Separate main thread for the native dialog; status polling stays responsive.
            result = subprocess.run([sys.executable, "-m", "builder.file_picker"],
                                    input=json.dumps({"initial": initial, "kind": kind, "language": language}), cwd=REPO, capture_output=True,
                                    text=True, encoding="utf-8")
            if result.returncode:
                raise ConfigError("Dateiauswahl konnte nicht geöffnet werden. Dateipfad direkt eingeben.")
            return json.loads(result.stdout)
        finally:
            with self.lock:
                self.picking_image = False

    def worker(self, image, output, config, packages=None):
        try:
            config = {**config}
            if "components" in config:
                config["components"] = [{**item, "archive": linux_path(item["archive"])}
                                        for item in config["components"]]
            args = ["python3", "-m", "builder.image", "--image", linux_path(image),
                    "--output", linux_path(output), "--cancel-file", linux_path(self.cancel_file)]
            if packages:
                args += ["--packages", linux_path(packages)]
            if os.name == "nt":
                args = ["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--cd", linux_path(REPO), "--exec", *args]
            with (output / "worker.log").open("w", encoding="utf-8") as errors:
                proc = subprocess.Popen(args, cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=errors, text=True, encoding="utf-8")
                proc.stdin.write(json.dumps(config))
                proc.stdin.close()
                for line in proc.stdout:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    with self.lock:
                        if "percent" in event:
                            self.state["percent"] = max(self.state["percent"], event["percent"])
                        if "message" in event:
                            self.state["message"] = event["message"]
                        if event.get("status") in ("complete", "failed", "cancelled"):
                            self.state.update(event)
                        if "cleanup_required" in event:
                            self.state["cleanup_required"] = event["cleanup_required"]
                code = proc.wait()
            with self.lock:
                if self.state["status"] == "running" or (code and self.state["status"] == "complete"):
                    self.state.update(status="failed", message="Bauprozess fehlgeschlagen. worker.log im Ausgabeordner prüfen.")
                if self.state["status"] == "complete":
                    self.state["output"] = str(output / "pi4-wlan.img.xz")
        except Exception as error:
            with self.lock:
                self.state.update(status="failed", message=str(error))

    def cancel(self):
        with self.lock:
            if self.state["status"] == "running" and self.cancel_file:
                self.cancel_file.touch()
                self.state["message"] = "Abbruch angefordert; Imagekopie wird ausgehängt"

def serve(open_browser=True, remote_enabled=True):
    app = Application(remote_enabled=remote_enabled)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, code, content, kind="application/json"):
            data = json.dumps(content, ensure_ascii=False).encode() if kind == "application/json" else content
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8" if kind.startswith("text/") or kind == "application/json" else kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != self.server.address:
                return self.send(403, {"message": "Unzulässiger Host"})
            if self.path == "/":
                return self.send(200, (REPO / "builder/ui.html").read_bytes(), "text/html")
            if self.path == "/assets/banner.png":
                return self.send(200, (REPO / "builder/assets/banner.png").read_bytes(), "image/png")
            if self.path in ("/assets/icons/folder-open.svg", "/assets/icons/eye.svg", "/assets/icons/eye-off.svg", "/assets/icons/plus.svg", "/assets/icons/minus.svg"):
                return self.send(200, (REPO / "builder" / self.path.lstrip("/")).read_bytes(), "image/svg+xml")
            if self.path == "/api/setup":
                return self.send(200, {"token": app.token, "image": str(REPO / "images" / BASE["filename"]),
                                       "base": BASE, "remote_enabled": app.remote_enabled})
            if self.path == "/api/status":
                with app.lock:
                    return self.send(200, app.state.copy())
            return self.send(404, {"message": "Nicht gefunden"})

        def do_POST(self):
            if (self.headers.get("Host") != self.server.address
                    or self.headers.get("Origin") != "http://" + self.server.address
                    or self.headers.get("X-Builder-Token") != app.token):
                return self.send(403, {"message": "Ungültige lokale Anfrage"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    raise ConfigError("Ungültige Anfragegröße.")
                payload = json.loads(self.rfile.read(size))
                if self.path == "/api/build":
                    app.start(payload)
                elif self.path == "/api/cancel":
                    app.cancel()
                elif self.path == "/api/browse":
                    return self.send(200, {"path": app.pick_image(payload.get("initial", ""), payload.get("kind", "image"), payload.get("language", "de"))})
                else:
                    return self.send(404, {"message": "Nicht gefunden"})
                self.send(200, {"ok": True})
            except (ValueError, TypeError, AttributeError) as error:
                self.send(400, {"message": str(error)})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.address = f"127.0.0.1:{server.server_port}"
    url = "http://" + server.address
    print(url, flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--with-remote", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    serve(not args.no_browser)
