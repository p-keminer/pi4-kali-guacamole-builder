import unittest

from builder.config import ConfigError, validate


def sample():
    return {"ssid": "Pi4", "devices": [
        {"name": "Test", "mac": "02:11:22:33:44:55", "password": "11111111"}
    ]}


class RemoteConfigurationTests(unittest.TestCase):
    def test_wifi_only_configuration_remains_valid(self):
        self.assertIsNone(validate(sample()).remote)

    def test_one_common_access_preserves_password_exactly(self):
        data = sample()
        for password in ("x", " ", "  Ä:<tag>&\"'🙂  "):
            with self.subTest(password_length=len(password)):
                data["remote"] = {"username": "kali", "password": password}
                access = validate(data).remote
                self.assertEqual(access.username, "kali")
                self.assertEqual(access.password, password)
                self.assertEqual(validate(data).devices[0].password, "11111111")

    def test_remote_fields_are_required_together(self):
        for remote in (None, [], {}, {"username": "kali"}, {"password": "x"},
                       {"username": "kali", "password": "x", "desktop_password": "y"}):
            with self.subTest(remote_type=type(remote).__name__):
                data = sample()
                data["remote"] = remote
                with self.assertRaises(ConfigError):
                    validate(data)

    def test_direct_ssh_defaults_off_and_accepts_only_booleans(self):
        data = sample()
        data["remote"] = {"username": "kali", "password": "x"}
        self.assertFalse(validate(data).remote.direct_ssh)
        for enabled in (True, False):
            data["remote"]["direct_ssh"] = enabled
            self.assertIs(validate(data).remote.direct_ssh, enabled)
        for enabled in (None, "true", "false", 0, 1, []):
            data["remote"]["direct_ssh"] = enabled
            with self.subTest(value=enabled), self.assertRaises(ConfigError):
                validate(data)

    def test_only_fixed_kali_account_is_accepted(self):
        data = sample()
        data["remote"] = {"username": "kali", "password": "x"}
        self.assertEqual(validate(data).remote.username, "kali")
        for username in ("root", "other", "", "0user", "user name", "user:name", "user\n", "a" * 33, 123):
            data["remote"] = {"username": username, "password": "x"}
            with self.subTest(username=username), self.assertRaises(ConfigError):
                validate(data)

    def test_password_must_be_nonempty_and_serializable_for_os_and_xml(self):
        data = sample()
        for password in (None, "", 123, "x\n", "x\r", "x\x00", "x\t", "x\x7f", "x\x85", "x\ud800", "x\ufffe"):
            data["remote"] = {"username": "kali", "password": password}
            with self.subTest(password_type=type(password).__name__), self.assertRaises(ConfigError):
                validate(data)

    def test_remote_password_not_in_repr_or_errors(self):
        secret = "PRIVATE-REMOTE-PASSWORD"
        data = sample()
        data["remote"] = {"username": "kali", "password": secret}
        self.assertNotIn(secret, repr(validate(data)))
        data["remote"]["password"] += "\n"
        with self.assertRaises(ConfigError) as error:
            validate(data)
        self.assertNotIn(secret, str(error.exception))


if __name__ == "__main__":
    unittest.main()
