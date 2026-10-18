import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from builder import web


class CapturedInput(io.StringIO):
    def close(self):
        self.sent = self.getvalue()
        super().close()


class FakeWorker:
    def __init__(self):
        self.stdin = CapturedInput()
        self.stdout = io.StringIO('{"status":"complete","percent":100,"message":"Fertig"}\n')

    def wait(self):
        return 0


class WebInputTests(unittest.TestCase):
    def run_request(self, download_only, remote_enabled=None, packages=False, direct_ssh=None, keyboard_layout=None):
        secret = "  Remote:<&\"'🙂  "
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            image = folder / "base.img.xz"
            image.write_bytes(b"fixture")
            payload = {"image": str(image), "ssid": "Pi4", "devices": [
                {"name": "Test", "mac": "02:11:22:33:44:55", "password": "11111111"}
            ]}
            include_remote = remote_enabled is not False
            if keyboard_layout is not None:
                payload["keyboard_layout"] = keyboard_layout
            if include_remote:
                payload["remote"] = {"username": "kali", "guacamole_password": secret}
                if direct_ssh is not None:
                    payload["remote"]["direct_ssh"] = direct_ssh
            if download_only:
                payload = {"image": str(image)}
            if packages:
                payload["packages"] = str(folder / "packages")
            app = web.Application() if remote_enabled is None else web.Application(remote_enabled=remote_enabled)
            worker = FakeWorker()
            with patch.object(web, "REPO", folder), patch.object(web.threading, "Thread") as thread, \
                    patch.object(web, "linux_path", side_effect=str), \
                    patch.object(web, "read_bundle") as read_bundle, \
                    patch.object(web.subprocess, "Popen", return_value=worker) as popen:
                app.start(payload, download_only=download_only)
                if packages:
                    read_bundle.assert_called_once_with(folder / "packages", web.BASE["sha256"],
                                                        include_remote=include_remote)
                else:
                    read_bundle.assert_not_called()
                scheduled = thread.call_args.kwargs
                scheduled["target"](*scheduled["args"])
                self.assertEqual(app.state["status"], "complete")
                self.assertNotIn(secret, repr(popen.call_args))
                self.assertNotIn(secret, repr(app.state))
                self.assertTrue(all(secret not in path.read_text(encoding="utf-8")
                                    for path in folder.rglob("*.log")))
                return json.loads(worker.stdin.sent), popen.call_args.args[0]

    def test_guacamole_credentials_reach_image_worker_only_through_stdin(self):
        config, command = self.run_request(download_only=False, direct_ssh=True)
        self.assertEqual(config["remote"], {"username": "kali", "guacamole_password": "  Remote:<&\"'🙂  ", "direct_ssh": True})
        self.assertEqual(config["devices"][0]["password"], "11111111")
        self.assertNotIn("--download-packages", command)

    def test_package_download_needs_and_receives_no_credentials(self):
        for remote_enabled in (None, False, True):
            with self.subTest(remote_enabled=remote_enabled):
                config, command = self.run_request(download_only=True, remote_enabled=remote_enabled)
                self.assertEqual(config, {})
                self.assertIn("--download-packages", command)
                self.assertEqual("--with-remote" in command, remote_enabled is not False)

    def test_default_build_includes_remote_access_with_ssh_off(self):
        config, _ = self.run_request(download_only=False)
        access = web.validate(config).remote
        self.assertEqual(access.username, "kali")
        self.assertFalse(access.direct_ssh)

    def test_keyboard_layout_reaches_worker_with_compatible_default(self):
        for layout in (None, "de", "us"):
            with self.subTest(layout=layout):
                config, _ = self.run_request(download_only=False, keyboard_layout=layout)
                self.assertEqual(web.validate(config).keyboard_layout, layout or "de")
                if layout is not None:
                    self.assertEqual(config["keyboard_layout"], layout)

    def test_explicit_switch_off_reaches_worker(self):
        config, _ = self.run_request(download_only=False, direct_ssh=False)
        self.assertIs(config["remote"]["direct_ssh"], False)

    def test_wifi_regression_mode_passes_only_wifi_configuration(self):
        config, command = self.run_request(download_only=False, remote_enabled=False)
        self.assertEqual(set(config), {"ssid", "devices"})
        self.assertEqual(config["devices"][0]["password"], "11111111")
        self.assertNotIn("--with-remote", command)

    def test_package_folder_matches_selected_server_mode(self):
        for remote_enabled in (None, False, True):
            with self.subTest(remote_enabled=remote_enabled):
                config, command = self.run_request(False, remote_enabled=remote_enabled, packages=True)
                self.assertEqual("remote" in config, remote_enabled is not False)
                self.assertIn("--packages", command)

    def test_wifi_regression_mode_rejects_remote_payload_before_starting_worker(self):
        with patch.object(web.threading, "Thread") as thread:
            with self.assertRaisesRegex(web.ConfigError, "ausschließlich das Steuer-WLAN"):
                web.Application(remote_enabled=False).start({"remote": {"username": "kali", "guacamole_password": "test"}})
            thread.assert_not_called()

    def test_default_mode_requires_complete_credentials_before_starting_worker(self):
        payload = {"ssid": "Pi4", "devices": [
            {"name": "Test", "mac": "02:11:22:33:44:55", "password": "11111111"}
        ]}
        for remote in (None, {"username": "kali", "guacamole_password": ""},
                       {"username": "kali", "password": "old-shared-password"}):
            with self.subTest(remote=remote), patch.object(web.threading, "Thread") as thread:
                if remote is not None:
                    payload["remote"] = remote
                with self.assertRaisesRegex(web.ConfigError, "Guacamole"):
                    web.Application().start(payload)
                thread.assert_not_called()

    def test_api_rejects_nonboolean_ssh_before_starting_worker(self):
        payload = {"ssid": "Pi4", "devices": [
            {"name": "Test", "mac": "02:11:22:33:44:55", "password": "11111111"}
        ], "remote": {"username": "kali", "guacamole_password": "test"}}
        for value in (None, "true", "false", 0, 1, []):
            with self.subTest(value=value), patch.object(web.threading, "Thread") as thread:
                payload["remote"]["direct_ssh"] = value
                with self.assertRaises(web.ConfigError):
                    web.Application().start(payload)
                thread.assert_not_called()

    def test_picker_receives_language_and_preserves_selected_path(self):
        app = web.Application()
        selected = "fixture/Ordner mit Ä/image.img.xz"
        for language in ("de", "en"):
            with self.subTest(language=language), patch.object(web.subprocess, "run") as run:
                run.return_value.returncode = 0
                run.return_value.stdout = json.dumps(selected)
                self.assertEqual(app.pick_image("fixture", "image", language), selected)
                self.assertEqual(json.loads(run.call_args.kwargs["input"]),
                                 {"initial": "fixture", "kind": "image", "language": language})
                self.assertFalse(app.picking_image)
        with patch.object(web.subprocess, "run") as run:
            for language in (None, True, "fr", "EN"):
                with self.subTest(language=language), self.assertRaises(web.ConfigError):
                    app.pick_image("fixture", language=language)
            run.assert_not_called()

    def test_setup_reports_server_mode_over_http(self):
        for remote_enabled in (None, False, True):
            with self.subTest(remote_enabled=remote_enabled):
                ready = threading.Event()
                servers = []

                class ReadyServer(web.ThreadingHTTPServer):
                    def serve_forever(self):
                        servers.append(self)
                        ready.set()
                        super().serve_forever(poll_interval=0.01)

                with patch.object(web, "ThreadingHTTPServer", ReadyServer), patch("builtins.print"):
                    options = {"open_browser": False}
                    if remote_enabled is not None:
                        options["remote_enabled"] = remote_enabled
                    thread = threading.Thread(target=web.serve, kwargs=options, daemon=True)
                    thread.start()
                    try:
                        self.assertTrue(ready.wait(3), "Testserver wurde nicht bereit")
                        with urlopen(f"http://127.0.0.1:{servers[0].server_port}/api/setup", timeout=3) as response:
                            setup = json.load(response)
                        self.assertIs(setup["remote_enabled"], remote_enabled is not False)
                        self.assertTrue(setup["token"])
                    finally:
                        if servers:
                            servers[0].shutdown()
                        thread.join(3)
                    self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
