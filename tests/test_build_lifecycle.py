import os
import lzma
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest

from builder.image import Build, Cancelled
from builder.config import validate


@unittest.skipUnless(os.name == "posix", "Linux image worker")
class LifecycleTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix' and os.geteuid() == 0, 'Root image preflight')
    def test_wrong_base_checksum_is_rejected_without_changing_input(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / 'wrong.img.xz'
            data = b'not the pinned official image'
            source.write_bytes(data)
            configuration = validate({'ssid': 'Pi4', 'devices': [
                {'name': 'fixture', 'mac': '02:11:22:33:44:55', 'password': '11111111'}]})
            build = Build(folder / 'cancel')
            with self.assertRaisesRegex(RuntimeError, 'Prüfsumme'):
                build.execute(source, folder / 'output', configuration)
            self.assertEqual(source.read_bytes(), data)
            self.assertIsNone(build.root)
            self.assertFalse((folder / 'output/pi4-wlan.img.xz').exists())

    def test_failed_command_surfaces_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            build = Build(Path(folder) / "cancel")
            with self.assertRaisesRegex(RuntimeError, "Code 7"):
                build.run([sys.executable, "-c", "print('specific failure');raise SystemExit(7)"])

    def test_cancel_does_not_start_command(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "cancel"
            marker.touch()
            with self.assertRaises(Cancelled):
                Build(marker).run([sys.executable, "-c", "raise RuntimeError('must not start')"])

    def test_cleanup_commands_run_after_cancel(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "cancel"
            marker.touch()
            self.assertEqual(Build(marker).run([sys.executable, "-c", "print('cleanup')"], cancellable=False).strip(), "cleanup")

    def test_cancel_terminates_running_child_and_cleans_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "cancel"
            build = Build(marker)
            started = time.monotonic()
            timer = threading.Timer(.4, marker.touch)
            timer.start()
            try:
                with self.assertRaises(Cancelled):
                    with build.workspace(Path(folder)) as work:
                        build.run([sys.executable, "-c", "import time; time.sleep(60)"])
            finally:
                timer.cancel()
            self.assertLess(time.monotonic() - started, 5)
            self.assertFalse(work.exists())

    def test_workspace_kept_if_loop_detach_failed(self):
        with tempfile.TemporaryDirectory() as folder:
            build = Build(Path(folder) / "cancel")
            with build.workspace(Path(folder)) as work:
                (work / "evidence").write_text("keep")
                build.loop = "/dev/loop-test"
            self.assertTrue((work / "evidence").exists())

    def test_unmounted_workspace_cleaned_after_error(self):
        with tempfile.TemporaryDirectory() as folder:
            build = Build(Path(folder) / "cancel")
            with self.assertRaises(RuntimeError):
                with build.workspace(Path(folder)) as work:
                    (work / "scratch").write_text("temporary")
                    raise RuntimeError("injected failure")
            self.assertFalse(work.exists())

    @unittest.skipUnless(shutil.which('xz'), 'Native xz required')
    def test_compressed_image_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source, compressed = folder / 'input.img', folder / 'output.xz'
            data = os.urandom(1024 * 1024) + bytes(4 * 1024 * 1024)
            source.write_bytes(data)
            Build(folder / 'cancel').compress(source, compressed)
            self.assertEqual(lzma.decompress(compressed.read_bytes()), data)


if __name__ == "__main__":
    unittest.main()
