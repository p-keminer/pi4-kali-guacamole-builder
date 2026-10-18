import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from builder.certificates import prepare
from builder.image import Build, Cancelled
from builder.web_access import render


@unittest.skipUnless(os.name == "posix" and shutil.which("openssl"), "Linux and OpenSSL required")
class CertificateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temporary.name)
        cls.build = Build(cls.folder / "cancel")
        cls.build.log = io.StringIO()
        cls.files = prepare(cls.build, cls.folder / "private", cls.folder / "first")

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_server_chain_ip_hostname_and_usage_verify_with_real_openssl(self):
        server = self.folder / "server.crt"
        server.write_text(self.files.server_certificate)
        result = subprocess.run(["openssl", "verify", "-x509_strict", "-purpose", "sslserver",
                                 "-verify_ip", "10.78.0.1", "-CAfile", str(self.folder / "first/pi4-ca.crt"),
                                 str(server)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        hostname = subprocess.run(["openssl", "verify", "-x509_strict", "-purpose", "sslserver",
                                   "-verify_hostname", "pi4", "-CAfile", str(self.folder / "first/pi4-ca.crt"),
                                   str(server)], capture_output=True, text=True)
        self.assertEqual(hostname.returncode, 0, hostname.stderr)
        wrong_ip = subprocess.run(["openssl", "verify", "-verify_ip", "10.78.0.2", "-CAfile",
                                   str(self.folder / "first/pi4-ca.crt"), str(server)], capture_output=True)
        self.assertNotEqual(wrong_ip.returncode, 0)
        wrong_hostname = subprocess.run(["openssl", "verify", "-verify_hostname", "other.test", "-CAfile",
                                         str(self.folder / "first/pi4-ca.crt"), str(server)], capture_output=True)
        self.assertNotEqual(wrong_hostname.returncode, 0)
        certificate = subprocess.check_output(["openssl", "x509", "-in", str(server), "-text", "-noout"], text=True)
        self.assertIn("CA:FALSE", certificate)
        self.assertIn("TLS Web Server Authentication", certificate)
        self.assertIn("IP Address:10.78.0.1", certificate)
        self.assertIn("DNS:pi4", certificate)
        self.assertNotIn("DNS:pi4.test", certificate)

    def test_rebuild_reuses_trust_anchor_but_rotates_server_key(self):
        key_path = self.folder / "private/ca/ca.key"
        previous_key = key_path.read_bytes()
        second = prepare(self.build, self.folder / "private", self.folder / "second")
        self.assertEqual(second.ca_certificate, self.files.ca_certificate)
        self.assertEqual(key_path.read_bytes(), previous_key)
        self.assertNotEqual(second.server_key, self.files.server_key)
        self.assertNotEqual(second.server_certificate, self.files.server_certificate)
        self.assertEqual((self.folder / "second/pi4-ca.crt").read_bytes(), (self.folder / "first/pi4-ca.crt").read_bytes())

    def test_ca_key_never_exported_into_image_or_output_or_logs(self):
        ca_key = (self.folder / "private/ca/ca.key").read_text()
        self.assertEqual({path.name for path in (self.folder / "first").iterdir()}, {"pi4-ca.crt"})
        self.assertNotIn("PRIVATE KEY", self.build.log.getvalue())
        self.assertNotIn(self.files.server_key, repr(self.files))
        files = render(self.files)
        self.assertTrue(all(ca_key not in content for _, content in files.values()))
        self.assertEqual(files["etc/pi4/tls/server.key"][0], 0o600)
        self.assertEqual((self.folder / "private/ca/ca.key").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.folder / "private").stat().st_mode & 0o777, 0o700)
        self.assertFalse(any(path.name.startswith(".server-") for path in (self.folder / "private").iterdir()))

    def test_partial_or_corrupt_ca_is_not_silently_replaced(self):
        for damage in ("missing-key", "corrupt-key", "wrong-key"):
            with self.subTest(damage=damage), tempfile.TemporaryDirectory() as temporary:
                folder = Path(temporary)
                shutil.copytree(self.folder / "private", folder / "private")
                key = folder / "private/ca/ca.key"
                if damage == "missing-key":
                    key.unlink()
                else:
                    key.write_text("invalid key" if damage == "corrupt-key" else self.files.server_key)
                before = {path.name: path.read_bytes() for path in key.parent.iterdir()}
                with self.assertRaisesRegex(RuntimeError, "Zertifikatsbasis"):
                    prepare(self.build, folder / "private", folder / "output")
                self.assertEqual({path.name: path.read_bytes() for path in key.parent.iterdir()}, before)
                self.assertFalse((folder / "output").exists())

    def test_cancellation_preserves_existing_ca(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            shutil.copytree(self.folder / "private", folder / "private")
            cancel = folder / "cancel"
            cancel.touch()
            before = (folder / "private/ca/ca.key").read_bytes()
            with self.assertRaises(Cancelled):
                prepare(Build(cancel), folder / "private", folder / "output")
            self.assertEqual((folder / "private/ca/ca.key").read_bytes(), before)
            self.assertFalse((folder / "output").exists())


if __name__ == "__main__":
    unittest.main()
