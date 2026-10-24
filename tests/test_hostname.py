from pathlib import Path
import tempfile
import unittest

from builder import hostname
from builder.config import ConfigError, DEFAULT_HOSTNAME, validate
from builder.image import Build


def sample(**values):
    return {"ssid": "Pi4", "devices": [
        {"name": "Phone", "mac": "02:11:22:33:44:55", "password": "11111111"}], **values}


class HostnameTests(unittest.TestCase):
    def test_default_and_normalization_do_not_change_ssid(self):
        self.assertEqual(validate(sample()).hostname, DEFAULT_HOSTNAME)
        for value, expected in (("  My-Pi-42  ", "my-pi-42"), ("a", "a"), ("a" * 63, "a" * 63)):
            config = validate(sample(hostname=value))
            self.assertEqual(config.hostname, expected)
            self.assertEqual(config.ssid, "Pi4")

    def test_invalid_names_cannot_inject_image_configuration(self):
        for value in (None, True, 123, "", " ", "a" * 64, "-pi", "pi-", "pi.local",
                      "pi_name", "äpi", "Kali", "pi\npreserve_hostname: false", "pi\0", "pi/../hosts"):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                validate(sample(hostname=value))

    def fixture(self, root):
        (root / "etc/cloud/cloud.cfg.d").mkdir(parents=True)
        (root / "etc/os-release").write_text("ID=kali\n")
        (root / "etc/hostname").write_text("kali-raspberrypi\n")
        (root / "etc/hosts").write_text(
            "127.0.0.1 localhost\n127.0.1.1 kali-raspberrypi kali-raspberrypi.local keep-alias # local\n"
            "::1 localhost ip6-localhost\n192.0.2.10 other-host\n")
        build = Build(root / "cancel")
        build.root = root
        return build

    def test_offline_identity_and_first_boot_preserve_other_hosts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build = self.fixture(root)
            hostname.install(build, "Field-Pi")
            self.assertEqual((root / "etc/hostname").read_text(), "field-pi\n")
            self.assertEqual((root / "etc/hosts").read_text(),
                "127.0.0.1 localhost\n127.0.1.1\tfield-pi keep-alias  # local\n"
                "::1 localhost ip6-localhost\n192.0.2.10 other-host\n")
            cloud = root / "etc/cloud/cloud.cfg.d/99-pi4-hostname.cfg"
            self.assertIn("preserve_hostname: true\nmanage_etc_hosts: false\n", cloud.read_text())
            first = (root / "etc/hosts").read_bytes()
            hostname.install(build, "field-pi")
            self.assertEqual((root / "etc/hosts").read_bytes(), first)

    def test_missing_local_hostname_row_is_added_without_losing_last_line(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build = self.fixture(root)
            (root / "etc/hosts").write_text("127.0.0.1 localhost")
            hostname.install(build, "pi-test")
            self.assertEqual((root / "etc/hosts").read_text(),
                             "127.0.0.1 localhost\n127.0.1.1\tpi-test\n")

    def test_ambiguous_base_aborts_before_modifying_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build = self.fixture(root)
            with (root / "etc/hosts").open("a") as stream:
                stream.write("127.0.1.1 another\n")
            with self.assertRaisesRegex(ValueError, "Mehrere"):
                hostname.install(build, "test-pi")
            self.assertEqual((root / "etc/hostname").read_text(), "kali-raspberrypi\n")

    @unittest.skipUnless(__import__("os").name == "posix", "Linux image filesystem")
    def test_symlink_is_rejected_without_touching_its_target(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build = self.fixture(root)
            target = root / "untouched"
            target.write_text("original")
            (root / "etc/hosts").unlink()
            (root / "etc/hosts").symlink_to(target)
            with self.assertRaisesRegex(ValueError, "Unsicherer"):
                hostname.install(build, "test-pi")
            self.assertEqual(target.read_text(), "original")
