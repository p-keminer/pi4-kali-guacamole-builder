import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from builder.packages import REQUIRED, read_bundle
from builder import wifi_driver
from builder.image import Build, Cancelled


class PackageBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.package = self.folder / "hostapd_1.0_arm64.deb"
        self.package.write_bytes(b"fixture archive content")
        source_data = b"fixture pinned driver source package"
        source_hash = hashlib.sha256(source_data).hexdigest()
        self.enterContext(patch.object(wifi_driver, "SOURCE_SHA256", source_hash))
        self.enterContext(patch.dict(wifi_driver.SOURCE_ARTIFACT, digest=source_hash))
        (self.folder / "artifacts").mkdir()
        self.source = self.folder / "artifacts" / wifi_driver.SOURCE_ARTIFACT["file"]
        self.source.write_bytes(source_data)
        self.data = {"format": 1, "architecture": "arm64", "base_sha256": "base",
                     "required": list(REQUIRED), "versions": dict.fromkeys(REQUIRED, "1.0"),
                     "artifacts": [{key: wifi_driver.SOURCE_ARTIFACT[key] for key in ("file", "algorithm", "digest")}],
                     "files": [{"file": self.package.name, "package": "hostapd", "version": "1.0",
                                "architecture": "arm64", "size": self.package.stat().st_size,
                                "sha256": hashlib.sha256(self.package.read_bytes()).hexdigest()}]}
        self.save()

    def save(self):
        (self.folder / "packages.json").write_text(json.dumps(self.data))

    def test_complete_manifest_and_files_are_accepted(self):
        self.assertEqual(read_bundle(self.folder, "base"), self.data)

    def test_missing_archive_is_named(self):
        self.package.unlink()
        with self.assertRaisesRegex(ValueError, "Paketdatei fehlt: hostapd"):
            read_bundle(self.folder, "base")

    def test_same_size_corruption_is_rejected(self):
        self.package.write_bytes(b"X" * self.package.stat().st_size)
        with self.assertRaisesRegex(ValueError, "beschädigt"):
            read_bundle(self.folder, "base")

    def test_missing_or_changed_driver_source_is_rejected(self):
        self.source.write_bytes(b"X" * self.source.stat().st_size)
        with self.assertRaisesRegex(ValueError, "geprüften Kali-Version"):
            read_bundle(self.folder, "base")
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, "Treiberpaket fehlt"):
            read_bundle(self.folder, "base")

    def test_old_bundle_without_driver_fix_is_rejected(self):
        del self.data["artifacts"]
        self.save()
        with self.assertRaisesRegex(ValueError, "aktuellen WLAN-/Desktop-Stand"):
            read_bundle(self.folder, "base")

    def test_different_base_and_module_set_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "anderen Kali-Image"):
            read_bundle(self.folder, "new base")
        self.data["required"].append("future-module")
        self.save()
        with self.assertRaisesRegex(ValueError, "benötigten Paketen"):
            read_bundle(self.folder, "base")

    def test_unlisted_file_and_parent_traversal_are_rejected(self):
        extra = self.folder / "extra.deb"
        extra.write_bytes(b"extra")
        with self.assertRaisesRegex(ValueError, "Prüfliste"):
            read_bundle(self.folder, "base")
        extra.unlink()
        self.data["files"][0]["file"] = "../hostapd.deb"
        self.save()
        with self.assertRaisesRegex(ValueError, "Paketdateiname"):
            read_bundle(self.folder, "base")

    def test_wrong_architecture_or_version_is_rejected(self):
        self.data["files"][0]["architecture"] = "amd64"
        self.save()
        with self.assertRaisesRegex(ValueError, "Paketarchitektur"):
            read_bundle(self.folder, "base")
        self.data["files"][0]["architecture"] = "arm64"
        self.data["files"][0]["version"] = "2.0"
        self.save()
        with self.assertRaisesRegex(ValueError, "Paketversionen"):
            read_bundle(self.folder, "base")

    def test_cancel_stops_checksum_verification(self):
        marker = self.folder / "cancel"
        marker.touch()
        with self.assertRaises(Cancelled):
            read_bundle(self.folder, "base", Build(marker).check_cancel)

    def test_failed_download_cleans_partial_output(self):
        class FailedDownload(Build):
            def _execute(self, image, output, configuration, **options):
                (options["staging"] / "incomplete.deb").write_bytes(b"partial")
                raise Cancelled()
        with self.assertRaises(Cancelled):
            FailedDownload(self.folder / "cancel").execute(self.folder / "base", self.folder / "out", download_only=True)
        self.assertEqual(list((self.folder / "out").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
