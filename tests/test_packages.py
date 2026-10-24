import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from builder.packages import REQUIRED, read_bundle
from builder import wifi_driver, packages, remote, components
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

    def test_optional_python_transition_keeps_existing_core_bundle_compatible(self):
        previous = ("hostapd", "dnsmasq", "nftables", "rfkill")
        self.data["required"] = list(previous)
        self.data["versions"] = dict.fromkeys(previous, "1.0")
        self.save()
        self.assertEqual(read_bundle(self.folder, "base"), self.data)
        for binding in ("python3-ldb", "python3-samba"):
            self.assertNotIn(binding, packages.required_packages(include_remote=True))
        for requested in ([], ["iproute2"], ["python3"], ["python3-libgpiod"]):
            with self.subTest(packages=requested):
                selected = (components.Component(components.Selection("test", "0.1.0", "a" * 64, "/local/test.tar.gz"),
                    {"packages": requested}, {}),)
                actual = packages.required_packages(components=selected)
                # Even a component without its own Python command needs the
                # Python desktop-help installer supplied with any selection.
                self.assertIn("python3", actual)
                for binding in ("python3-ldb", "python3-samba"):
                    self.assertIn(binding, actual)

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

    def test_component_bundle_locks_archive_hash_even_with_same_packages(self):
        selected = (components.Component(components.Selection("test", "0.1.1", "a" * 64, "/local/test.tar.gz"),
                                         {"packages": []}, {}),)
        self.data["required"] = list(packages.required_packages(components=selected))
        self.data["versions"] = dict.fromkeys(self.data["required"], "1.0")
        self.data["components"] = components.locks(selected)
        self.save()
        self.assertEqual(read_bundle(self.folder, "base", components=selected), self.data)
        self.data["components"][0]["sha256"] = "b" * 64
        self.save()
        with self.assertRaisesRegex(ValueError, "Komponenten"):
            read_bundle(self.folder, "base", components=selected)

    def test_component_bundle_cannot_be_used_for_unselected_core_build(self):
        self.data["components"] = [{"id": "test", "version": "0.1.1", "sha256": "a" * 64}]
        self.save()
        with self.assertRaisesRegex(ValueError, "Komponenten"):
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

    def test_remote_bundle_requires_and_verifies_pinned_xfdesktop_source(self):
        content = b"fixture complete xfdesktop source"
        artifact = {"file": "xfdesktop-4.20.2.tar.bz2", "algorithm": "sha256",
                    "digest": hashlib.sha256(content).hexdigest()}
        path = self.folder / "artifacts" / artifact["file"]
        path.write_bytes(content)
        with patch.object(remote, "ARTIFACTS", (artifact,)):
            self.data["required"] = list(packages.required_packages(include_remote=True))
            self.data["versions"] = dict.fromkeys(self.data["required"], "1.0")
            self.data["artifacts"].append(artifact)
            self.save()
            self.assertEqual(read_bundle(self.folder, "base", include_remote=True), self.data)
            path.write_bytes(b"X" * len(content))
            with self.assertRaisesRegex(ValueError, "Guacamole-Datei beschädigt: xfdesktop"):
                read_bundle(self.folder, "base", include_remote=True)

    def test_remote_bundle_without_xfdesktop_source_is_rejected(self):
        artifact = {"file": "xfdesktop-4.20.2.tar.bz2", "algorithm": "sha256", "digest": "0" * 64}
        with patch.object(remote, "ARTIFACTS", (artifact,)):
            self.data["required"] = list(packages.required_packages(include_remote=True))
            self.data["versions"] = dict.fromkeys(self.data["required"], "1.0")
            self.save()
            with self.assertRaisesRegex(ValueError, "aktuellen WLAN-/Desktop-Stand"):
                read_bundle(self.folder, "base", include_remote=True)


if __name__ == "__main__":
    unittest.main()
