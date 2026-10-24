import os
from pathlib import Path
import tempfile
import unittest

from builder.network import prepare_unused_sslh_generator


@unittest.skipUnless(os.name == 'posix', 'Native Linux generator-mask symlinks required')
class UnusedGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.vendor = self.root / 'usr/lib/systemd/system-generators/systemd-sslh-generator'
        self.vendor.parent.mkdir(parents=True)
        self.vendor.write_bytes(b'unchanged vendor bytes')
        self.target = self.root / 'etc/systemd/system-generators/systemd-sslh-generator'

    def test_only_unused_generator_masked_and_vendor_bytes_retained(self):
        self.assertTrue(prepare_unused_sslh_generator(self.root))
        self.assertEqual(os.readlink(self.target), '/dev/null')
        self.assertEqual(self.vendor.read_bytes(), b'unchanged vendor bytes')
        self.assertFalse(prepare_unused_sslh_generator(self.root))
        self.assertFalse((self.root / 'etc/systemd/system/sslh.service').exists())

    def test_existing_configuration_is_refused_before_creating_mask(self):
        for kind in ('legacy', 'directory', 'linked-directory'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                vendor = root / self.vendor.relative_to(self.root)
                vendor.parent.mkdir(parents=True)
                vendor.write_bytes(b'vendor')
                (root / 'etc').mkdir()
                if kind == 'legacy':
                    (root / 'etc/sslh.cfg').write_text('existing')
                elif kind == 'linked-directory':
                    (root / 'etc/sslh').symlink_to('/missing')
                else:
                    (root / 'etc/sslh').mkdir()
                    (root / 'etc/sslh/local.cfg').write_text('existing')
                with self.assertRaisesRegex(RuntimeError, 'Konfiguration'):
                    prepare_unused_sslh_generator(root)
                self.assertFalse((root / self.target.relative_to(self.root)).is_symlink())

    def test_foreign_override_and_linked_parent_are_preserved(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_text('custom override')
        with self.assertRaisesRegex(RuntimeError, 'override'):
            prepare_unused_sslh_generator(self.root)
        self.assertEqual(self.target.read_text(), 'custom override')
        self.target.unlink()
        self.target.parent.rmdir()
        self.target.parent.symlink_to('/tmp')
        with self.assertRaisesRegex(RuntimeError, 'Generatorverzeichnis'):
            prepare_unused_sslh_generator(self.root)

    def test_missing_vendor_does_not_create_policy(self):
        self.vendor.unlink()
        self.assertFalse(prepare_unused_sslh_generator(self.root))
        self.assertFalse(self.target.is_symlink())
