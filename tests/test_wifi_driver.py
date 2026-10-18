"""Verify the source boundary and, optionally, rebuild the actual pinned DEB."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from builder import wifi_driver


class SourceVerificationTests(unittest.TestCase):
    def test_unknown_or_missing_source_is_rejected_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "driver.deb"
            with self.assertRaisesRegex(ValueError, "fehlt"):
                wifi_driver.verify_source(source)
            source.write_bytes(b"not the official package")
            class NoCommands:
                def check_cancel(self):
                    pass
                def run(self, *args):
                    raise AssertionError("Unverified package must not be extracted")
            with self.assertRaisesRegex(ValueError, "geprüften Kali-Version"):
                wifi_driver.repack(NoCommands(), source, Path(temporary) / "output")

    def test_cancelled_source_check_does_not_read_the_package(self):
        def cancelled():
            raise InterruptedError("cancelled")
        with self.assertRaises(InterruptedError):
            wifi_driver.verify_source(Path("nonexistent.deb"), cancelled)


class RealPackageTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix" and shutil.which("dpkg-deb") and shutil.which("patch")
                         and os.environ.get("PI4_WIFI_SOURCE_DEB"),
                         "Needs Linux dpkg/patch and PI4_WIFI_SOURCE_DEB pointing to the official DEB")
    def test_actual_repack_changes_only_reviewed_source_and_package_metadata(self):
        class NativeBuild:
            def check_cancel(self):
                pass
            def run(self, arguments):
                return subprocess.check_output(arguments, stderr=subprocess.STDOUT, text=True)
        def read_archive(path, option):
            data = subprocess.check_output(["dpkg-deb", option, str(path)])
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                return {m.name.lstrip("./"): (m.mode, archive.extractfile(m).read())
                        for m in archive.getmembers() if m.isfile()}
        source = Path(os.environ["PI4_WIFI_SOURCE_DEB"])
        with tempfile.TemporaryDirectory() as temporary:
            result = wifi_driver.repack(NativeBuild(), source, Path(temporary))
            before = read_archive(source, "--fsys-tarfile")
            actual = read_archive(result, "--fsys-tarfile")
            after = {name.replace("brcmfmac-nexmon-6.12.2+pi4.1/", "brcmfmac-nexmon-6.12.2/"): content
                     for name, content in actual.items()}
            self.assertEqual(before.keys(), after.keys())
            self.assertTrue(all(before[name][0] == after[name][0] for name in before))
            changed = {name for name in before if before[name][1] != after[name][1]}
            expected = {f"usr/src/brcmfmac-nexmon-6.12.2/{name}" for name in
                        ("cfg80211.c", "p2p.c", "p2p.h", "dkms.conf")}
            expected.add("usr/share/doc/brcmfmac-nexmon-dkms/changelog.gz")
            self.assertEqual(changed, expected)
            for name, (_, expected_hash) in wifi_driver.HASHES.items():
                self.assertEqual(hashlib.sha256(after[f"usr/src/brcmfmac-nexmon-6.12.2/{name}"][1]).hexdigest(),
                                 expected_hash)
            old_control = read_archive(source, "--ctrl-tarfile")
            control = read_archive(result, "--ctrl-tarfile")
            for name in ("postinst", "prerm"):
                self.assertEqual(control[name], (old_control[name][0], old_control[name][1].replace(
                    b"DKMS_VERSION=6.12.2\n", b"DKMS_VERSION=6.12.2+pi4.1\n")))
            for line in control["md5sums"][1].decode().splitlines():
                digest, name = line.split("  ", 1)
                self.assertEqual(hashlib.md5(actual[name][1]).hexdigest(), digest)
            self.assertIn(b"Version: 6.12.2+pi4.1\n", control["control"][1])


if __name__ == "__main__":
    unittest.main()
