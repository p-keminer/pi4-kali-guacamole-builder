from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from builder import keyboard
from builder.config import ConfigError


class KeyboardImageTests(unittest.TestCase):
    def test_both_layouts_use_image_configuration_and_save_only_console_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "etc").mkdir()
            (root / "etc/os-release").write_text("ID=kali\n")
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
