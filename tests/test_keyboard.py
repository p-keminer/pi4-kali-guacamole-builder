from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from builder import keyboard
from builder.config import ConfigError


class KeyboardImageTests(unittest.TestCase):
    def make_image(self, root):
        (root / "etc/cloud").mkdir(parents=True)
        (root / "etc/os-release").write_text("ID=kali\n")
        cloud = ('users:\n  - default\nruncmd:\n'
                 '  - localectl set-x11-keymap "us" pc105\n'
                 '  - setupcon -k --force || true\n'
                 '  - touch /etc/cloud/cloud-init.disabled\n')
        (root / "etc/cloud/cloud.cfg").write_text(cloud)
        return cloud

    def test_both_layouts_use_image_configuration_and_save_only_console_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_image(root)
            build = SimpleNamespace(root=root, write=Mock(), chroot=Mock())
            for layout in ("de", "us"):
                with self.subTest(layout=layout):
                    build.write.reset_mock()
                    build.chroot.reset_mock()
                    keyboard.install(build, layout)
                    path, contents, mode = build.write.call_args.args
                    self.assertEqual(path, "etc/default/keyboard")
                    self.assertIn(f'XKBLAYOUT="{layout}"\n', contents)
                    self.assertIn('XKBMODEL="pc105"\n', contents)
                    self.assertEqual(mode, 0o644)
                    # The host console must never receive loadkeys/setupcon setup.
                    build.chroot.assert_called_once_with("setupcon", "--keyboard-only", "--save-only")

    def test_first_boot_and_console_agree_and_unrelated_initialization_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = self.make_image(root)
            def write(relative, content, mode):
                (root / relative).parent.mkdir(parents=True, exist_ok=True)
                (root / relative).write_text(content)
                (root / relative).chmod(mode)
            build = SimpleNamespace(root=root, write=write, chroot=Mock())
            # Includes a repeated build and a later language change.
            for layout in ("de", "de", "us"):
                with self.subTest(layout=layout):
                    keyboard.install(build, layout)
                    cloud = (root / "etc/cloud/cloud.cfg").read_text()
                    self.assertEqual(cloud, original.replace('"us"', f'"{layout}"'))
                    self.assertIn(f'XKBLAYOUT="{layout}"', (root / "etc/default/keyboard").read_text())

    def test_unknown_or_conflicting_first_boot_keyboard_command_fails_before_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = self.make_image(root)
            build = SimpleNamespace(root=root, write=Mock(), chroot=Mock())
            for content in (original.replace('"us"', '"fr"'), original + '  - localectl set-x11-keymap "us" pc105\n'):
                (root / "etc/cloud/cloud.cfg").write_text(content)
                with self.assertRaisesRegex(ValueError, "Erststart"):
                    keyboard.install(build, "de")
            build.write.assert_not_called()
            build.chroot.assert_not_called()

    def test_invalid_layout_or_unmounted_root_cannot_write_or_run_commands(self):
        with tempfile.TemporaryDirectory() as temporary:
            build = SimpleNamespace(root=Path(temporary), write=Mock(), chroot=Mock())
            with self.assertRaises(ValueError):
                keyboard.install(build, "de")
            for layout in (None, "en", "de; command", True):
                with self.subTest(layout=layout), self.assertRaises(ConfigError):
                    keyboard.install(build, layout)
            build.write.assert_not_called()
            build.chroot.assert_not_called()


if __name__ == "__main__":
    unittest.main()
