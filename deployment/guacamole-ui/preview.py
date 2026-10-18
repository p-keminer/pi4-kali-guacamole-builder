"""Loopback-only visual fixture using the unchanged official Guacamole WAR.

No SSH/VNC, real login or product backend. The only credentials are preview/preview.
This file is not part of the extension JAR. It makes desktop/mobile layout review
possible before the runtime is available; it is not an end-to-end acceptance test.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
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
    template_names = [n for n in archive.namelist() if "/templates/" in n and n.endswith(".html")]
    fragments = [(RESOURCES / name).read_text("utf-8") for name in manifest["html"]]
    # Guacamole's servlet normally injects extension HTML into cached templates.
    # This fixture applies the same documented before/after selector operations.
    injector = """
angular.module('pi4PreviewHtml', ['templates-main']).run(['$templateCache', function(cache) {
  NAMES.forEach(function(name) {
    var original = cache.get(name);
    if (typeof original !== 'string') return;
    var dom = $('<div>').html(original);
    FRAGMENTS.forEach(function(fragment) {
      var parts = $('<div>').html(fragment), meta = parts.find('meta').first();
      var operation = meta.attr('name'), selector = meta.attr('content');
      meta.remove();
      dom.find(selector).each(function() {
        if (operation === 'after-children') $(this).append(parts.html());
        else if (operation === 'before-children') $(this).prepend(parts.html());
        else if (operation === 'before') $(this).before(parts.html());
        else if (operation === 'after') $(this).after(parts.html());
      });
    });
    cache.put(name, dom.html());
  });
}]);
angular.module('index').requires.splice(angular.module('index').requires.indexOf('pi4Ui'), 0, 'pi4PreviewHtml');
""".replace("NAMES", json.dumps(template_names)).replace("FRAGMENTS", json.dumps(fragments))
    javascript = (RESOURCES / "pi4.js").read_bytes() + injector.encode()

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
            elif form.get("token") == ["preview-token"] or (form.get("username") == ["preview"] and form.get("password") == ["preview"]):
                self.send({"authToken": "preview-token", "username": "preview", "dataSource": "default", "availableDataSources": ["default"]})
            else:
                self.send({"type": "INVALID_CREDENTIALS", "message": "Preview login", "expected": [{"name": "username", "type": "USERNAME"}, {"name": "password", "type": "PASSWORD"}]}, status=403)

        def do_GET(self):
            name = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
            if name in {"_preview-320", "_preview-375", "_preview-768"}:
                width = int(name.rsplit("-", 1)[1])
                # A real iframe viewport exercises the official responsive CSS.
                # This wrapper is test-only, outside the rendered product page.
                markup = f'<!doctype html><meta charset="utf-8"><title>Guacamole UI – Layoutfixture {width}px</title><body style="margin:0;background:#101721;color:#f0f4fa;font:16px sans-serif"><p style="text-align:center">Layoutfixture · {width} px · keine SSH-/VNC-Verbindung</p><iframe title="Guacamole Layout" src="/" style="display:block;margin:auto;border:1px solid #3b526b;width:{width}px;height:812px"></iframe>'
                self.send(markup.encode(), "text/html")
            elif name == "api/languages":
                self.send({"de": "Deutsch", "en": "English"})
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
                self.send(javascript, "application/javascript")
            elif name == "app.css":
                self.send((RESOURCES / "pi4.css").read_bytes(), "text/css")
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
    print(f"Guacamole UI fixture: http://127.0.0.1:{server.server_port}/ (preview/preview)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        archive.close()


if __name__ == "__main__":
    main()
