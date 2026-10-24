import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock

from builder.certificates import CertificateFiles, prepare
from builder.image import Build
from builder.web_access import install, render


class WebAccessInstallTests(unittest.TestCase):
    def test_unexpected_nginx_configuration_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            default = root / "etc/nginx/sites-enabled/default"
            default.parent.mkdir(parents=True)
            default.write_text("existing custom configuration")
            build = Mock(root=root)
            with self.assertRaisesRegex(RuntimeError, "Standardkonfiguration"):
                install(build, CertificateFiles("ca", "server", "key"))
            self.assertEqual(default.read_text(), "existing custom configuration")
            build.write.assert_not_called()
            build.chroot.assert_not_called()


NGINX = os.environ.get("PI4_TEST_NGINX") or shutil.which("nginx")


@unittest.skipUnless(os.name == "posix" and NGINX and shutil.which("openssl"), "Linux, nginx and OpenSSL required")
class NginxEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        folder = Path(cls.temporary.name)
        folder.chmod(0o755)
        build = Build(folder / "cancel")
        build.log = io.StringIO()
        build.root = folder / "image"
        cls.certificates = prepare(build, folder / "private", folder / "export")

        class Upstream(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_GET(self):
                if "cache-check=1" in self.path:
                    modified = self.headers.get("If-Modified-Since")
                    tag = self.headers.get("If-None-Match")
                    self.send_response(304 if modified or tag else 200)
                    self.send_header("Content-Length", "0")
                    if modified:
                        self.send_header("X-Received-Modified", modified)
                    if tag:
                        self.send_header("X-Received-Tag", tag)
                    self.end_headers()
                    return
                if self.headers.get("Upgrade", "").lower() == "websocket":
                    accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] +
                                                          "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
                    self.send_response(101)
                    self.send_header("Upgrade", "websocket")
                    self.send_header("Connection", "Upgrade")
                    self.send_header("Sec-WebSocket-Accept", accept)
                    self.end_headers()
                    self.connection.settimeout(5)
                    frame = self.rfile.read(8)
                    payload = bytes(frame[6 + i] ^ frame[2 + i % 4] for i in range(2))
                    self.wfile.write(b"\x81\x02" + payload)
                    self.wfile.flush()
                    self.close_connection = True
                    return
                payload = json.dumps({"path": self.path, "proto": self.headers.get("X-Forwarded-Proto"),
                                      "forwarded": self.headers.get("X-Forwarded-For")}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        cls.backend = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        cls.addClassCleanup(cls.backend.server_close)
        cls.addClassCleanup(cls.backend.shutdown)
        threading.Thread(target=cls.backend.serve_forever, daemon=True).start()

        def unused_port():
            with socket.socket() as handle:
                handle.bind(("127.0.0.1", 0))
                return handle.getsockname()[1]

        cls.http_port, cls.https_port = unused_port(), unused_port()
        for relative, (mode, content) in render(cls.certificates).items():
            if relative.endswith("pi4-remote.conf"):
                content = content.replace("0.0.0.0:80 ", f"127.0.0.1:{cls.http_port} ")
                content = content.replace("0.0.0.0:443 ", f"127.0.0.1:{cls.https_port} ")
                content = content.replace("http://127.0.0.1:8080", f"http://127.0.0.1:{cls.backend.server_port}")
                content = content.replace("/etc/pi4/tls/", str(build.root / "etc/pi4/tls") + "/")
            build.write(relative, content, mode)
        configuration = folder / "nginx.conf"
        configuration.write_text(f"pid {folder}/nginx.pid;\nerror_log stderr;\nevents {{}}\nhttp {{\n"
                                 f"client_body_temp_path {folder}/body;\nproxy_temp_path {folder}/proxy;\n"
                                 f"fastcgi_temp_path {folder}/fastcgi;\nuwsgi_temp_path {folder}/uwsgi;\nscgi_temp_path {folder}/scgi;\n"
                                 f"include {build.root}/etc/nginx/conf.d/pi4-remote.conf;\n}}\n")
        command = [NGINX, "-p", str(folder), "-c", str(configuration), "-e", "stderr"]
        checked = subprocess.run([*command, "-t"], capture_output=True, text=True)
        if checked.returncode:
            raise AssertionError(checked.stderr)
        cls.nginx_log = tempfile.TemporaryFile()
        cls.addClassCleanup(cls.nginx_log.close)
        cls.nginx = subprocess.Popen([*command, "-g", "daemon off;"], stdout=cls.nginx_log, stderr=subprocess.STDOUT)

        def stop_nginx():
            cls.nginx.terminate()
            cls.nginx.wait(timeout=10)

        cls.addClassCleanup(stop_nginx)
        for _ in range(50):
            try:
                with socket.create_connection(("127.0.0.1", cls.https_port), timeout=.2):
                    break
            except OSError:
                time.sleep(.1)
        else:
            cls.nginx_log.seek(0)
            raise AssertionError(cls.nginx_log.read().decode())
        cls.tls = ssl.create_default_context(cadata=cls.certificates.ca_certificate)

    def connect_tls(self):
        return self.tls.wrap_socket(socket.create_connection(("127.0.0.1", self.https_port), timeout=5),
                                    server_hostname="10.78.0.1")

    def test_http_exposes_only_public_certificate(self):
        for path, expected in (("/cert", 200), ("/pi4-ca.crt", 200), ("/", 404), ("/remote/", 404),
                               ("/server.key", 404), ("/ca.key", 404),
                               ("/cert/extra", 404), ("/pi4-ca.crt/extra", 404)):
            with self.subTest(path=path):
                connection = http.client.HTTPConnection("127.0.0.1", self.http_port, timeout=5)
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    body = response.read().decode()
                    self.assertEqual(response.status, expected)
                    self.assertNotIn("PRIVATE KEY", body)
                    if expected == 200:
                        self.assertEqual(body, self.certificates.ca_certificate)
                        self.assertIn('filename="pi4-ca.crt"', response.getheader("Content-Disposition"))
                        self.assertEqual(response.getheader("Content-Type"), "application/x-x509-ca-cert")
                finally:
                    connection.close()

    def test_https_certificate_download_uses_same_public_ca(self):
        for path, expected in (("/cert", 200), ("/cert/extra", 404), ("/ca.key", 404), ("/server.key", 404)):
            with self.subTest(path=path):
                connection = http.client.HTTPConnection("10.78.0.1", self.https_port, timeout=5)
                connection.sock = self.connect_tls()
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    body = response.read().decode()
                    self.assertEqual(response.status, expected)
                    self.assertNotIn("PRIVATE KEY", body)
                    if expected == 200:
                        self.assertEqual(body, self.certificates.ca_certificate)
                        self.assertEqual(response.getheader("Content-Disposition"), 'attachment; filename="pi4-ca.crt"')
                        self.assertEqual(response.getheader("Content-Type"), "application/x-x509-ca-cert")
                finally:
                    connection.close()

    def test_https_preserves_context_path_and_replaces_forwarded_client_header(self):
        connection = http.client.HTTPConnection("10.78.0.1", self.https_port, timeout=5)
        connection.sock = self.connect_tls()
        try:
            connection.request("GET", "/remote/api/session?test=1", headers={"X-Forwarded-For": "untrusted"})
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            data = json.loads(response.read())
            self.assertEqual(data, {"path": "/remote/api/session?test=1", "proto": "https", "forwarded": "127.0.0.1"})
        finally:
            connection.close()

    def test_websocket_upgrade_and_frame_cross_tls_proxy(self):
        with self.connect_tls() as connection:
            connection.sendall(b"GET /remote/websocket-tunnel HTTP/1.1\r\nHost: 10.78.0.1\r\n"
                               b"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                               b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
            response = b""
            while not response.endswith(b"\r\n\r\n"):
                block = connection.recv(1)
                self.assertTrue(block)
                response += block
            self.assertTrue(response.startswith(b"HTTP/1.1 101"), response)
            connection.sendall(b"\x81\x82\x00\x00\x00\x00hi")
            frame = b""
            while len(frame) < 4:
                block = connection.recv(4 - len(frame))
                self.assertTrue(block)
                frame += block
            self.assertEqual(frame, b"\x81\x02hi")

    def test_entry_document_reloads_but_asset_and_api_validators_are_preserved(self):
        future = "Tue, 01 Jan 2030 00:00:00 GMT"
        for path, status in (("/remote/", 200), ("/remote/index.html", 200),
                             ("/remote/app.js", 304), ("/remote/app.css", 304),
                             ("/remote/api/session", 304)):
            for headers in ({"If-Modified-Since": future}, {"If-None-Match": '"old-index"'},
                            {"If-Modified-Since": future, "If-None-Match": '"old-index"'}):
                with self.subTest(path=path, headers=headers):
                    connection = http.client.HTTPConnection("10.78.0.1", self.https_port, timeout=5)
                    connection.sock = self.connect_tls()
                    try:
                        connection.request("GET", path + "?cache-check=1", headers=headers)
                        response = connection.getresponse()
                        response.read()
                        self.assertEqual(response.status, status)
                        self.assertEqual(response.getheader("X-Received-Modified"),
                                         headers.get("If-Modified-Since") if status == 304 else None)
                        self.assertEqual(response.getheader("X-Received-Tag"),
                                         headers.get("If-None-Match") if status == 304 else None)
                    finally:
                        connection.close()


if __name__ == "__main__":
    unittest.main()
