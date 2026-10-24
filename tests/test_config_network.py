import copy
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from builder.config import ConfigError, validate
from builder.network import prepare_base, prepare_ssh_alias, render


def sample():
    return {"ssid": "Pi4", "devices": [{"name": "Test", "mac": "02:11:22:33:44:55", "password": "11111111"}]}


class ConfigurationTests(unittest.TestCase):
    def test_simple_password_and_private_mac_are_valid(self):
        self.assertEqual(validate(sample()).ssid, "Pi4")

    def test_only_wpa_length_no_complexity(self):
        for password in ("a" * 8, " " * 8, "a" * 63):
            data = sample()
            data["devices"][0]["password"] = password
            self.assertEqual(validate(data).devices[0].password, password)
        for password in ("a" * 7, "a" * 64):
            data["devices"][0]["password"] = password
            with self.assertRaises(ConfigError):
                validate(data)

    def test_mac_normalization(self):
        data = sample()
        data["devices"][0]["mac"] = " 02-AA-BB-CC-DD-EE "
        self.assertEqual(validate(data).devices[0].mac, "02:aa:bb:cc:dd:ee")

    def test_bad_and_duplicate_mac_rejected(self):
        for mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "01:11:22:33:44:55", "abc"):
            data = sample()
            data["devices"][0]["mac"] = mac
            with self.assertRaises(ConfigError):
                validate(data)
        data = sample()
        data["devices"].append(copy.deepcopy(data["devices"][0]))
        with self.assertRaises(ConfigError):
            validate(data)

    def test_empty_devices_cannot_open_access(self):
        data = sample()
        data["devices"] = []
        with self.assertRaises(ConfigError):
            validate(data)

    def test_ssid_limits_are_bytes_not_characters(self):
        data = sample()
        data["ssid"] = "ä" * 16
        validate(data)
        data["ssid"] += "ä"
        with self.assertRaises(ConfigError):
            validate(data)

    def test_control_injection_rejected(self):
        data = sample()
        for value in ("Pi4\nwpa=0", "Pi4\x00", ""):
            data["ssid"] = value
            with self.assertRaises(ConfigError):
                validate(data)

    def test_password_not_in_repr_or_error(self):
        data = sample()
        data["devices"][0]["password"] = "DO-NOT-LOG-THIS"
        self.assertNotIn("DO-NOT-LOG-THIS", repr(validate(data)))
        data["devices"][0]["password"] += "\n"
        with self.assertRaises(ConfigError) as raised:
            validate(data)
        self.assertNotIn("DO-NOT-LOG-THIS", str(raised.exception))


class NetworkTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix', 'Linux SSH alias fixture')
    def test_known_ssh_alias_can_be_replaced_by_own_mask(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            alias = root / "etc/systemd/system/sshd.service"
            alias.parent.mkdir(parents=True)
            for target in ("/usr/lib/systemd/system/ssh.service", "/lib/systemd/system/ssh.service", "ssh.service"):
                alias.symlink_to(target)
                prepare_ssh_alias(root)
                self.assertFalse(alias.is_symlink())
            alias.symlink_to("/dev/null")
            prepare_ssh_alias(root)
            self.assertEqual(alias.readlink(), Path("/dev/null"))

    @unittest.skipUnless(os.name == 'posix', 'Linux SSH alias fixture')
    def test_foreign_ssh_service_and_alias_are_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            alias = root / "etc/systemd/system/sshd.service"
            alias.parent.mkdir(parents=True)
            alias.write_text("[Service]\nExecStart=/custom/sshd\n")
            with self.assertRaises(RuntimeError):
                prepare_ssh_alias(root)
            self.assertIn("/custom/sshd", alias.read_text())
            alias.unlink()
            alias.symlink_to("/custom/sshd.service")
            with self.assertRaises(RuntimeError):
                prepare_ssh_alias(root)
            self.assertEqual(str(alias.readlink()), "/custom/sshd.service")

    def test_only_known_ethernet_profile_is_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "etc/network/interfaces.d/eth0"
            profile.parent.mkdir(parents=True)
            unrelated = profile.with_name("custom")
            unrelated.write_text("iface custom inet manual\n")
            profile.write_text("auto eth0\n    allow-hotplug eth0\n    iface eth0 inet dhcp\n")
            prepare_base(root)
            self.assertFalse(profile.exists())
            self.assertEqual(unrelated.read_text(), "iface custom inet manual\n")
            prepare_base(root)

    def test_unknown_ethernet_profile_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "etc/network/interfaces.d/eth0"
            profile.parent.mkdir(parents=True)
            content = "auto eth0\niface eth0 inet static\naddress 192.0.2.10/24\n"
            profile.write_text(content)
            with self.assertRaisesRegex(RuntimeError, "Unbekanntes Ethernetprofil"):
                prepare_base(root)
            self.assertEqual(profile.read_text(), content)

    def test_wpa_standard_vector_and_no_wildcard_psk(self):
        data = sample()
        data["ssid"] = "IEEE"
        data["devices"][0]["password"] = "password"
        files = render(validate(data))
        # Published WPA passphrase/SSID PBKDF2 vector, independent fixed expectation.
        expected = "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e"
        self.assertEqual(files["etc/hostapd/pi4.psk"], (0o600, "02:11:22:33:44:55 " + expected + "\n"))
        self.assertNotIn("wpa_passphrase=", files["etc/hostapd/hostapd.conf"][1])
        self.assertIn("macaddr_acl=1", files["etc/hostapd/hostapd.conf"][1])

    def test_ssid_change_rederives_key(self):
        old = sample()
        new = copy.deepcopy(old)
        new["ssid"] = "Changed"
        self.assertNotEqual(render(validate(old))["etc/hostapd/pi4.psk"], render(validate(new))["etc/hostapd/pi4.psk"])

    def test_each_device_gets_only_its_key(self):
        data = sample()
        data["devices"].append({"name": "Zwei", "mac": "02:11:22:33:44:66", "password": "22222222"})
        lines = render(validate(data))["etc/hostapd/pi4.psk"][1].splitlines()
        self.assertEqual(len(lines), 2)
        self.assertNotEqual(lines[0].split()[1], lines[1].split()[1])
        self.assertTrue(lines[1].startswith("02:11:22:33:44:66 "))

    def test_password_never_written_as_plaintext(self):
        data = sample()
        data["devices"][0]["password"] = "Test-only-not-plaintext"
        files = render(validate(data))
        self.assertTrue(all(data["devices"][0]["password"] not in content for _, content in files.values()))

    def test_hostapd_ssid_is_encoded(self):
        data = sample()
        data["ssid"] = 'Pi #4 "test"'
        hostap = render(validate(data))["etc/hostapd/hostapd.conf"][1]
        self.assertIn("ssid2=" + data["ssid"].encode().hex(), hostap)


if __name__ == "__main__":
    unittest.main()
