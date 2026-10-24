"""Regression checks for the archive-to-filesystem CI contract."""
import os
from pathlib import Path
import unittest

from builder import components
from tests import test_components as fixtures
from tools import check_component_sets as sets


class ComponentSetTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ComponentTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def catalog(self):
        return {item["id"]: item for item in components.catalog(self.fixture.folder)}

    def test_dependency_closure_includes_required_but_not_optional_components(self):
        self.fixture.archive(self.fixture.manifest("base", version="0.1.10", target="usr/local/bin/base"))
        leaf = self.fixture.manifest("leaf", target="usr/local/bin/leaf")
        leaf.update(requires=["base"], minimum_versions={"base": "0.1.9", "optional": "1.0.0"})
        self.fixture.archive(leaf)
        selected = sets.dependency_set(self.catalog(), ["leaf"])
        self.assertEqual([item.id for item in selected], ["base", "leaf"])
        components.load_selected(selected)

    def test_missing_dependency_and_cycle_fail(self):
        leaf = self.fixture.manifest("leaf")
        leaf["requires"] = ["missing"]
        self.fixture.archive(leaf)
        with self.assertRaisesRegex(ValueError, "Missing required"):
            sets.dependency_set(self.catalog(), ["leaf"])
        with self.assertRaisesRegex(ValueError, "cycle"):
            sets.dependency_set({"a": {"requires": ["b"]}, "b": {"requires": ["a"]}}, ["a"])

    def test_old_dependency_fails_before_fixture_install(self):
        self.fixture.archive(self.fixture.manifest("base", version="0.1.1", target="usr/local/bin/base"))
        leaf = self.fixture.manifest("leaf", target="usr/local/bin/leaf")
        leaf.update(requires=["base"], minimum_versions={"base": "0.1.2"})
        self.fixture.archive(leaf)
        with self.assertRaisesRegex(ValueError, "nicht kompatibel"):
            sets.verify_set("old", sets.dependency_set(self.catalog(), ["leaf"]))

    def test_conflicting_selected_payloads_fail(self):
        self.fixture.archive(self.fixture.manifest("first"))
        self.fixture.archive(self.fixture.manifest("second"))
        with self.assertRaisesRegex(ValueError, "dieselben Pfade"):
            sets.verify_set("conflict", sets.dependency_set(self.catalog(), ["first", "second"]))

    def test_modified_archive_is_not_accepted_after_catalog_read(self):
        archive = self.fixture.archive()
        selected = sets.dependency_set(self.catalog(), ["demo"])
        with Path(archive.archive).open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            sets.verify_set("changed", selected)

    def test_fixture_refuses_unreviewed_chroot_commands(self):
        build = sets.FixtureBuild(self.fixture.folder)
        policy = "automations-wifi-policy.service"
        for command in [("systemctl", "start", "tor"), ("sh", "-c", "echo unwanted"),
                        ("systemctl", "restart", policy), ("systemctl", "enable", "--now", policy)]:
            with self.assertRaisesRegex(ValueError, "Unexpected fixture"):
                build.chroot(*command)
        self.assertFalse(build.calls)
        commands = [("systemd-analyze", "verify", policy), ("systemctl", "enable", policy)]
        for command in commands:
            with self.assertRaisesRegex(ValueError, "Unexpected fixture"):
                build.chroot(*command, accepted=(0,))
            build.chroot(*command)
        self.assertEqual(build.calls, [{"args": command, "options": {}} for command in commands])

    def test_missing_independent_package_cannot_silently_pass_all_group(self):
        self.fixture.archive()
        with self.assertRaisesRegex(ValueError, "workflow catalog"):
            sets.run_group(self.fixture.folder, "all", ["demo", "missing-independent"])
        with self.assertRaises(ValueError):
            sets.run_group(self.fixture.folder, "all", ["demo", "demo"])

    @unittest.skipUnless(os.name == "posix" and os.geteuid() == 0, "Root-owned Linux fixture")
    def test_native_install_and_baseline_report(self):
        self.fixture.archive()
        report = sets.run_group(self.fixture.folder, "individual")
        self.assertTrue(report["passed"])
        result = report["sets"][0]
        self.assertEqual(result["payload_files"], 3)
        self.assertEqual(result["help_documents"], 2)
        self.assertEqual(result["packages"], ["python3", "xdg-user-dirs"])
        baseline = sets.run_group(self.fixture.folder, "baseline")["sets"][0]
        self.assertEqual(baseline["payload_files"], 0)
        self.assertFalse(baseline["recorded_chroot_calls"])

    @unittest.skipUnless(os.name == "posix" and os.geteuid() == 0, "Root-owned Linux fixture")
    def test_actual_launcher_and_tor_policy_is_assembled_without_execution(self):
        selected = self.fixture.dependency_archives()
        selected = (self.fixture.archive(self.fixture.launcher_manifest()), *selected[1:])
        report = sets.verify_set("privacy", selected)
        self.assertTrue(report["passed"])
        self.assertEqual(report["help_documents"], 8)
        calls = [call["args"] for call in report["recorded_chroot_calls"]]
        self.assertIn(("/usr/bin/dpkg-query", "--search", "/usr/bin/auto"), calls)
        self.assertIn(("systemctl", "mask", "tor.service", "tor@.service", "tor@default.service"), calls)
        self.assertFalse(any("start" in call or "restart" in call or "--now" in call for call in calls))


if __name__ == "__main__":
    unittest.main()
