import os
import hashlib
from contextlib import redirect_stdout
import io
import json
import lzma
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from builder import image as image_module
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

    @unittest.skipUnless(os.name == 'posix' and os.geteuid() == 0, 'Root image preflight')
    def test_simulated_amd64_root_aborts_before_install_and_cleans(self):
        self.check_simulated_abort()

    @unittest.skipUnless(os.name == 'posix' and os.geteuid() == 0, 'Root image preflight')
    def test_primary_failure_survives_unmount_failure_and_keeps_workspace(self):
        self.check_simulated_abort(fail_unmount=True)

    @unittest.skipUnless(os.name == 'posix' and os.geteuid() == 0, 'Root image preflight')
    def test_cancellation_survives_unmount_failure_and_keeps_workspace(self):
        self.check_simulated_abort(fail_unmount=True, cancel=True)

    def check_simulated_abort(self, *, fail_unmount=False, cancel=False):
        """Exercise real worker flow with simulated mounts/chroot, not an amd64 image."""
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder / 'architecture-fixture.img.xz'
            data = lzma.compress(b'architecture test fixture' + bytes(8192))
            source.write_bytes(data)
            work_base = folder / 'isolated-workspaces'
            loop = str(folder / 'simulated-loop')
            Path(loop + 'p2').touch()
            calls = []
            resources = {'attached': False, 'mounted': False}
            cleanup_failure = RuntimeError('umount failed: target is busy')
            cancellation = Cancelled('Build abgebrochen.')

            class FixtureBuild(Build):
                def run(self, args, **options):
                    # No subprocess is executed. Unexpected operations fail the test.
                    calls.append(tuple(args))
                    if args[:2] == ['sfdisk', '--json']:
                        return json.dumps({'partitiontable': {'label': 'dos', 'sectorsize': 512,
                            'partitions': [{'start': 2, 'size': 2, 'type': 'c'},
                                           {'start': 4, 'size': 8, 'type': '83'}]}})
                    if args[:4] == ['sfdisk', '--no-reread', '-N', '2']:
                        return ''
                    if args[:4] == ['losetup', '--find', '--show', '--partscan']:
                        resources['attached'] = True
                        return loop
                    if args in (['e2fsck', '-pf', loop + 'p2'], ['resize2fs', loop + 'p2']):
                        return ''
                    if args == ['mount', loop + 'p2', str(self.root)]:
                        resources['mounted'] = True
                        (self.root / 'etc').mkdir()
                        (self.root / 'etc/os-release').write_text('ID=kali\n')
                        return ''
                    if args == ['chroot', str(self.root), 'dpkg', '--print-architecture']:
                        if cancel:
                            raise cancellation
                        return 'amd64\n'
                    if args == ['umount', str(self.root)]:
                        if options.get('cancellable') is not False:
                            raise AssertionError('Cleanup must ignore cancellation')
                        if fail_unmount:
                            raise cleanup_failure
                        resources['mounted'] = False
                        return ''
                    if args == ['losetup', '--detach', loop] and not resources['mounted']:
                        resources['attached'] = False
                        return ''
                    if args == ['blockdev', '--flushbufs', loop] and not resources['mounted']:
                        if options.get('cancellable') is not False:
                            raise AssertionError('Cleanup must ignore cancellation')
                        return ''
                    raise AssertionError(f'Unexpected external operation: {args[0]}')

            def isolated_path(value):
                return work_base if value == '/var/tmp/kali-pi4-builder' else Path(value)

            config = validate({'ssid': 'Pi4', 'devices': [
                {'name': 'fixture', 'mac': '02:11:22:33:44:55', 'password': '11111111'}]})
            build = FixtureBuild(folder / 'cancel')
            with (patch.object(image_module, 'Path', isolated_path),
                  patch.dict(image_module.BASE, sha256=hashlib.sha256(data).hexdigest()),
                  patch.object(image_module.shutil, 'which', return_value='/fixture/tool'),
                  patch.object(image_module.package_bundle, 'install') as install_packages,
                  patch.object(image_module.wifi_driver, 'install') as install_driver,
                  patch.object(image_module, 'prepare_base') as prepare_network,
                  patch.object(image_module, 'render') as render_network,
                  redirect_stdout(io.StringIO()) as stdout):
                message = 'Build abgebrochen.' if cancel else 'Das Image verwendet nicht ARM64'
                with self.assertRaisesRegex(Cancelled if cancel else RuntimeError, message) as caught:
                    build.execute(source, folder / 'output', config)
                for operation in (install_packages, install_driver, prepare_network, render_network):
                    operation.assert_not_called()
            self.assertIn(('chroot', str(build.root), 'dpkg', '--print-architecture'), calls)
            events = [json.loads(line) for line in stdout.getvalue().splitlines()]
            if fail_unmount:
                self.assertIs(build.cleanup_error, cleanup_failure)
                self.assertEqual(calls[-1], ('umount', str(build.root)))
                self.assertNotIn(('losetup', '--detach', loop), calls)
                self.assertEqual(resources, {'attached': True, 'mounted': True})
                self.assertEqual(build.loop, loop)
                self.assertTrue(build.root.parent.exists())
                self.assertIn({'cleanup_required': str(build.root.parent)}, events)
                report = build.error_message(caught.exception)
                self.assertTrue(report.startswith(message))
                self.assertIn('Aufräumen fehlgeschlagen: umount failed: target is busy', report)
                if cancel:
                    self.assertIs(caught.exception, cancellation)
            else:
                self.assertIsNone(build.cleanup_error)
                self.assertEqual(calls[-3:], [('umount', str(build.root)),
                                            ('blockdev', '--flushbufs', loop),
                                            ('losetup', '--detach', loop)])
                self.assertEqual(resources, {'attached': False, 'mounted': False})
                self.assertIsNone(build.loop)
                self.assertFalse(build.root.parent.exists())
                self.assertEqual(list(work_base.iterdir()), [])
                self.assertFalse(any('cleanup_required' in event for event in events))
            self.assertEqual(source.read_bytes(), data)
            self.assertFalse((folder / 'output/pi4-wlan.img.xz').exists())
            self.assertFalse((folder / 'output/manifest.json').exists())

    def test_main_reports_primary_and_cleanup_failures(self):
        for error, status, code in ((RuntimeError('original installation failure'), 'failed', 1),
                                    (Cancelled('Build abgebrochen.'), 'cancelled', 2)):
            with self.subTest(status=status):
                build = Build('/unused-cancel')
                build.cleanup_error = RuntimeError('umount failed: target is busy')
                with (patch.object(image_module, 'Build', return_value=build),
                      patch.object(build, 'execute', side_effect=error),
                      patch.object(sys, 'argv', ['builder.image', '--image', 'unused.img.xz',
                                   '--output', 'unused-output', '--cancel-file', '/unused-cancel',
                                   '--download-packages']), redirect_stdout(io.StringIO()) as stdout):
                    self.assertEqual(image_module.main(), code)
                event = json.loads(stdout.getvalue())
                self.assertEqual(event['status'], status)
                self.assertEqual(event['message'], str(error) +
                                 '\n\nAufräumen fehlgeschlagen: umount failed: target is busy')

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
