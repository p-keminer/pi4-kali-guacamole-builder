import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from builder import fan
from builder.config import ConfigError, FanConfiguration, validate
from builder.image import Build


BASE_BOOT = """# Kali Pi firmware configuration
dtparam=audio=on
camera_auto_detect=1
display_auto_detect=1
auto_initramfs=1
dtoverlay=vc4-kms-v3d
max_framebuffers=2
disable_fw_kms_setup=1
disable_overscan=1
arm_boost=1
[cm4]
otg_mode=1
[cm5]
dtoverlay=dwc2,dr_mode=host
[all]
"""
CMDLINE = "console=ttyS0,115200 console=tty1 root=PARTUUID=fixture-02 rootfstype=ext4 rootwait\n"
SELECTED = {"id": "fan-control", "version": "0.1.0", "sha256": "1" * 64,
            "archive": "/local/fan-control-0.1.0.tar.gz"}


def config(**extra):
    return {"ssid": "Pi4", "devices": [{"name": "test", "mac": "02:00:00:00:00:01", "password": "testpass"}], **extra}


class FanConfigurationTests(unittest.TestCase):
    def test_unselected_has_no_fan_and_selected_defaults_to_off(self):
        self.assertIsNone(validate(config()).fan)
        self.assertEqual(validate(config(components=[SELECTED])).fan, FanConfiguration(False, 60, 50))

    def test_explicit_policy_requires_selected_component_even_if_disabled(self):
        with self.assertRaisesRegex(ConfigError, "fan-control"):
            validate(config(fan={"enabled": False, "on_celsius": 60, "off_celsius": 50}))

    def test_valid_temperature_extremes_and_both_start_modes(self):
        for enabled in (False, True):
            for on, off in ((60, 50), (21, 20), (80, 79), (80, 20)):
                with self.subTest(enabled=enabled, on=on, off=off):
                    policy = {"enabled": enabled, "on_celsius": on, "off_celsius": off}
                    self.assertEqual(fan.summary(validate(config(components=[SELECTED], fan=policy)).fan), policy)

    def test_invalid_types_missing_fields_and_thresholds_rejected(self):
        bad = [None, {}, {"enabled": False}, {"enabled": False, "on_celsius": 60, "off_celsius": 50, "pin": 14}]
        for enabled in (None, 0, 1, "false"):
            bad.append({"enabled": enabled, "on_celsius": 60, "off_celsius": 50})
        for on, off in ((True, 20), (60, False), (60.0, 50), (60, "50"), (81, 50), (60, 19), (50, 50), (49, 50)):
            bad.append({"enabled": False, "on_celsius": on, "off_celsius": off})
        for value in bad:
            with self.subTest(policy=value), self.assertRaises(ConfigError):
                validate(config(components=[SELECTED], fan=value))


class BootConfigurationTests(unittest.TestCase):
    def test_pin_and_millidegrees_are_explicit_and_only_known_console_removed(self):
        boot, cmdline = fan.configure_boot(BASE_BOOT, CMDLINE, FanConfiguration(True, 65, 45))
        self.assertIn("[pi4]\nenable_uart=0\ndtoverlay=gpio-fan,gpiopin=14,temp=65000,hyst=20000\n[all]", boot)
        self.assertIn("dtoverlay=vc4-kms-v3d", boot)
        self.assertIn("[cm5]\ndtoverlay=dwc2,dr_mode=host", boot)
        self.assertEqual(cmdline, CMDLINE.replace("console=ttyS0,115200 ", ""))

    def test_serial0_alias_is_removed_and_no_serial_console_is_valid(self):
        for cmdline in (CMDLINE.replace("ttyS0", "serial0"), CMDLINE.replace("console=ttyS0,115200 ", "")):
            self.assertNotIn("serial0", fan.configure_boot(BASE_BOOT, cmdline, FanConfiguration())[1])

    def test_owned_block_is_idempotent_and_thresholds_can_be_updated(self):
        first = fan.configure_boot(BASE_BOOT, CMDLINE, FanConfiguration())
        self.assertEqual(fan.configure_boot(*first, FanConfiguration()), first)
        updated, _ = fan.configure_boot(*first, FanConfiguration(True, 70, 55))
        self.assertEqual(updated.count("dtoverlay=gpio-fan"), 1)
        self.assertIn("temp=70000,hyst=15000", updated)

    def test_foreign_gpio_uart_include_and_overlay_conflicts_rejected(self):
        for setting in ("enable_uart=1", "dtoverlay=gpio-fan,gpiopin=14", "dtoverlay=disable-bt",
                        "dtoverlay=pwm", "dtparam=uart0=on", "gpio=14=op,dh", "gpio=0-27=ip",
                        "include usercfg.txt", "cmdline=other.txt", "overlay_prefix=other/",
                        "device_tree=custom.dtb", "init_uart_clock=48000000", "[tryboot]"):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                fan.configure_boot(BASE_BOOT + setting + "\n", CMDLINE, FanConfiguration())

    def test_foreign_console_or_debug_configuration_rejected(self):
        for token in ("console=ttyS0,9600", "console=ttyAMA0,115200", "console=serial1,115200",
                      "earlycon", "earlycon=uart8250,mmio32,0xfe215040", "kgdboc=ttyS0", "kgdbwait"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                fan.configure_boot(BASE_BOOT, CMDLINE.strip() + " " + token + "\n", FanConfiguration())

    def test_modified_owned_block_is_not_silently_replaced(self):
        initial, cmdline = fan.configure_boot(BASE_BOOT, CMDLINE, FanConfiguration())
        for value in (initial.replace("gpiopin=14", "gpiopin=15"), initial + fan.block(FanConfiguration()),
                      initial.replace("hyst=10000", "hyst=9999")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                fan.configure_boot(value, cmdline, FanConfiguration())

    def test_multiline_or_empty_kernel_command_line_rejected(self):
        for value in ("", "\n", CMDLINE + "extra\n"):
            with self.assertRaises(ValueError):
                fan.configure_boot(BASE_BOOT, value, FanConfiguration())


class FanImageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.root = self.folder / "image"
        self.boot = self.root / "boot/firmware"
        (self.boot / "overlays").mkdir(parents=True)
        (self.root / "etc/systemd/system").mkdir(parents=True)
        (self.root / "etc/os-release").write_text("ID=kali\n")
        (self.root / "etc/systemd/system" / fan.SERVICE).write_text("[Service]\nExecStart=/fixture\n")
        (self.boot / "config.txt").write_text(BASE_BOOT)
        (self.boot / "cmdline.txt").write_text(CMDLINE)
        (self.boot / "overlays/gpio-fan.dtbo").write_bytes(b"fixture native overlay")
        self.build = Build(self.folder / "cancel")
        self.build.root, self.build.boot = self.root, self.boot
        self.calls = []
        self.build.chroot = lambda *args: self.calls.append(args)

    def test_disabled_mode_enables_off_holder_without_starting_any_service(self):
        fan.install(self.build, FanConfiguration())
        self.assertEqual(self.calls, [("systemd-analyze", "verify", fan.SERVICE), ("systemctl", "enable", fan.SERVICE)])
        self.assertIn("dtoverlay=gpio-fan", (self.boot / "config.txt").read_text())

    def test_auto_mode_disables_off_holder_and_preserves_hdmi_console(self):
        fan.install(self.build, FanConfiguration(True, 70, 55))
        self.assertEqual(self.calls[-1], ("systemctl", "disable", fan.SERVICE))
        self.assertIn("console=tty1", (self.boot / "cmdline.txt").read_text())

    def test_no_selection_has_no_filesystem_or_service_effects(self):
        fan.install(None, None)
        self.assertEqual(self.calls, [])

    def test_missing_component_or_native_overlay_fails_before_boot_edits(self):
        for relative in ("etc/systemd/system/" + fan.SERVICE, "boot/firmware/overlays/gpio-fan.dtbo"):
            target = self.root / relative
            data = target.read_bytes()
            target.unlink()
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                fan.install(self.build, FanConfiguration())
            self.assertEqual((self.boot / "config.txt").read_text(), BASE_BOOT)
            self.assertEqual(self.calls, [])
            target.write_bytes(data)

    def test_conflict_or_invalid_service_does_not_modify_boot_files(self):
        with patch.object(self.build, "chroot", side_effect=RuntimeError("invalid unit")), self.assertRaises(RuntimeError):
            fan.install(self.build, FanConfiguration())
        self.assertEqual((self.boot / "config.txt").read_text(), BASE_BOOT)
        (self.boot / "config.txt").write_text(BASE_BOOT + "enable_uart=1\n")
        with self.assertRaises(ValueError):
            fan.install(self.build, FanConfiguration())
        self.assertEqual((self.boot / "cmdline.txt").read_text(), CMDLINE)

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_overlay_parent_symlink_rejected_before_boot_edits(self):
        overlays = self.boot / "overlays"
        external = self.folder / "external-overlays"
        overlays.rename(external)
        overlays.symlink_to(external, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            fan.install(self.build, FanConfiguration())
        self.assertEqual((self.boot / "config.txt").read_text(), BASE_BOOT)
        self.assertEqual((self.boot / "cmdline.txt").read_text(), CMDLINE)
        self.assertEqual((external / "gpio-fan.dtbo").read_bytes(), b"fixture native overlay")
        self.assertEqual(self.calls, [])

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_symlink_boot_file_and_outside_boot_mount_rejected(self):
        path = self.boot / "config.txt"
        path.unlink()
        outside = self.folder / "external-config"
        outside.write_text(BASE_BOOT)
        path.symlink_to(outside)
        with self.assertRaises(ValueError):
            fan.install(self.build, FanConfiguration())
        self.assertEqual(outside.read_text(), BASE_BOOT)
        self.build.boot = self.folder
        with self.assertRaises(ValueError):
            fan.install(self.build, FanConfiguration())

    def test_manifest_contains_selected_values_only(self):
        for selected in (False, True):
            with self.subTest(selected=selected):
                cfg = validate(config(components=[SELECTED])) if selected else validate(config())
                output = self.folder / ("selected" if selected else "base")
                output.mkdir()
                result = output / "pi4-wlan.img.xz"
                with patch.object(self.build, "compress", side_effect=lambda disk, path: path.write_bytes(b"image")), \
                     patch.object(self.build, "hash_file", return_value="a" * 64), patch.object(self.build, "progress"):
                    self.build.finish_image(self.folder / "raw", output, result, cfg, "base=1\n")
                manifest = json.loads((output / "manifest.json").read_text())
                self.assertEqual(manifest.get("fan"), {"enabled": False, "on_celsius": 60, "off_celsius": 50} if selected else None)


if __name__ == "__main__":
    unittest.main()
