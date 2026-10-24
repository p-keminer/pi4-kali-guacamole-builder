"""Loopback-only visual fixture using the unchanged official Guacamole WAR.

No SSH/VNC, real login or product backend. The only credentials are kali/preview.
This file is not part of the extension JAR. It makes desktop/mobile layout review
possible before the runtime is available; it is not an end-to-end acceptance test.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, unquote
from zipfile import ZipFile


RESOURCES = Path(__file__).with_name("resources")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("war", type=Path)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    archive = ZipFile(args.war)
    manifest = json.loads((RESOURCES / "guac-manifest.json").read_text("utf-8"))
    fragments = [(RESOURCES / name).read_text("utf-8") for name in manifest["html"]]

    class Handler(BaseHTTPRequestHandler):
        def send(self, body, mime="application/json", status=200):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") or mime == "application/json" else ""))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_HEAD(self):
            self.send(b"")

        def do_DELETE(self):
            self.send(b"")

        def do_POST(self):
            size = min(int(self.headers.get("Content-Length", "0")), 65536)
            form = parse_qs(self.rfile.read(size).decode())
            if urlsplit(self.path).path != "/api/tokens":
                self.send({}, status=404)
            elif form.get("token") == ["preview-token"] or (form.get("username") == ["kali"] and form.get("password") == ["preview"]):
                self.send({"authToken": "preview-token", "username": "kali", "dataSource": "default", "availableDataSources": ["default"]})
            else:
                self.send({"type": "INVALID_CREDENTIALS", "message": "Preview login", "expected": [{"name": "username", "type": "USERNAME"}, {"name": "password", "type": "PASSWORD"}]}, status=403)

        def do_GET(self):
            name = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
            if name in {"_preview-320", "_preview-375", "_preview-768", "_controls-320", "_controls-375", "_controls-768"}:
                width = int(name.rsplit("-", 1)[1])
                source = "/_controls" if name.startswith("_controls-") else "/"
                # A real iframe viewport exercises the official responsive CSS.
                # This wrapper is test-only, outside the rendered product page.
                markup = f'<!doctype html><meta charset="utf-8"><title>Guacamole UI – Layoutfixture {width}px</title><body style="margin:0;background:#101721;color:#f0f4fa;font:16px sans-serif"><p style="text-align:center">Layoutfixture · {width} px · keine SSH-/VNC-Verbindung</p><iframe title="Guacamole Layout" src="{source}" style="display:block;margin:auto;border:1px solid #3b526b;width:{width}px;height:812px"></iframe>'
                self.send(markup.encode(), "text/html")
            elif name == "_controls":
                # Instantiate genuine upstream directives without a client or
                # tunnel. This demonstrates layout, never runtime behaviour.
                index = archive.read("index.html").decode()
                head = re.search(r"<head>(.*?)</head>", index).group(1)
                scripts = "".join(re.findall(r"<script[^>]*>.*?</script>", index))
                markup = ('<!doctype html><html ng-app="index"><head>' + head +
                    '<style>.fixture-label{margin:24px 16px;color:#b9c9dc}.fixture-dialog{position:relative;display:block;height:auto;background:none}.fixture-dialog .notification{margin:auto}.fixture-keys{position:relative!important;height:auto!important;margin:24px 0}.fixture-keys .text-input{position:relative!important}</style></head>'
                    '<body ng-controller="pi4ControlsFixture" ng-cloak><p class="fixture-label">Komponenten-Layoutfixture · keine SSH-/VNC-Verbindung</p>'
                    '<p class="fixture-label">Native Linux-Zugangsdatenabfrage</p><div class="client-status-modal fixture-dialog"><guac-notification notification="parameters"></guac-notification></div>'
                    '<p class="fixture-label">Native mobile Bedienleiste</p><div class="text-input-container fixture-keys"><guac-text-input></guac-text-input></div>'
                    '<p class="fixture-label" role="status">{{fixtureMessage}}</p>' + scripts + '<script src="/_controls.js"></script></body></html>')
                self.send(markup.encode(), "text/html")
            elif name in {"_credentials", "_shell-layout"}:
                # Native viewport/modal/form without a tunnel. This isolates
                # keyboard-sized layout checks from the user's live desktop.
                index = archive.read("index.html").decode()
                head = re.search(r"<head>(.*?)</head>", index).group(1)
                scripts = "".join(re.findall(r"<script[^>]*>.*?</script>", index))
                content = ('<div class="client-status-modal shown"><guac-modal>'
                    '<guac-notification notification="parameters"></guac-notification>'
                    '</guac-modal></div>') if name == "_credentials" else '<p>Layoutfixture · keine SSH-Verbindung</p>'
                bottom = '' if name == "_credentials" else '<div class="text-input-container"><guac-text-input></guac-text-input></div>'
                markup = ('<!doctype html><html ng-app="index"><head>' + head + '</head>'
                    '<body class="client" ng-controller="pi4ControlsFixture" ng-cloak>'
                    '<guac-viewport><div class="client-view"><div class="client-view-content" pi4-desktop-viewport>'
                    '<div class="client-body">' + content + '</div><div class="client-bottom">' + bottom + '</div>'
                    '</div></div></guac-viewport>' + scripts + '<script src="/_controls.js"></script></body></html>')
                self.send(markup.encode(), "text/html")
            elif name == "_controls.js":
                self.send(Path(__file__).with_name("preview-controls.js").read_bytes(), "application/javascript")
            elif name == "api/languages":
                self.send({"de": "Deutsch", "en": "English"})
            elif name == "api/patches":
                # Keep Guacamole 1.6.0's real templateRequestDecorator in charge
                # of extension HTML. Do not prepatch its template cache here.
                self.send(fragments)
            elif name.endswith("/connectionGroups/ROOT/tree"):
                self.send({"identifier": "ROOT", "name": "ROOT", "type": "ORGANIZATIONAL", "childConnectionGroups": [], "childConnections": [
                    {"identifier": "Desktop", "name": "Desktop", "protocol": "vnc", "parentIdentifier": "ROOT", "attributes": {}, "activeConnections": 0},
                    {"identifier": "Shell", "name": "Shell", "protocol": "ssh", "parentIdentifier": "ROOT", "attributes": {}, "activeConnections": 0}
                ]})
            elif name.endswith("/effectivePermissions") or name.endswith("/permissions"):
                self.send({"connectionPermissions": {"Desktop": ["READ"], "Shell": ["READ"]}, "connectionGroupPermissions": {}, "sharingProfilePermissions": {}, "userPermissions": {}, "userGroupPermissions": {}, "systemPermissions": []})
            elif name.startswith("api/"):
                self.send({} if name.endswith("activeConnections") else [])
            elif name == "app.js":
                self.send(b"\n".join((RESOURCES / item).read_bytes() for item in manifest["js"]), "application/javascript")
            elif name == "app.css":
                self.send(b"\n".join((RESOURCES / item).read_bytes() for item in manifest["css"]), "text/css")
            elif name.startswith("app/ext/pi4/"):
                relative = name.removeprefix("app/ext/pi4/")
                if relative not in manifest["resources"]:
                    self.send({}, status=404)
                else:
                    self.send((RESOURCES / relative).read_bytes(), manifest["resources"][relative])
            elif name in {"translations/de.json", "translations/en.json"}:
                translation = json.loads(archive.read(name))
                overlay = json.loads((RESOURCES / name).read_text("utf-8"))
                for key, values in overlay.items():
                    translation.setdefault(key, {}).update(values)
                self.send(translation)
            elif name in archive.namelist():
                self.send(archive.read(name), mimetypes.guess_type(name)[0] or "application/octet-stream")
            else:
                self.send({}, status=404)

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Guacamole UI fixture: http://127.0.0.1:{server.server_port}/ (kali/preview)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        archive.close()


if __name__ == "__main__":
    main()
