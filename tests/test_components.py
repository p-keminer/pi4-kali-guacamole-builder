import copy
import gzip
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from builder import components, packages
from builder.config import validate, ConfigError


def json_bytes(value):
    return (json.dumps(value, sort_keys=True) + "\n").encode()


class ComponentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)

    def manifest(self, identifier="demo", version="0.1.1", target="usr/local/bin/demo", docs=True):
        data = {"schema_version": 1, "id": identifier, "version": version,
                "name": "Component " + identifier, "description": "Selected test component", "default_enabled": False,
                "targets": {"distributions": ["kali"], "architectures": ["arm64"]}, "packages": ["python3"],
                "files": [{"source": "kali/python/demo.py", "destination": target, "mode": "0755"}]}
        if docs:
            for language in ("de", "en"):
                data["files"].append({"source": f"kali/python/docs/{language}/{identifier}.txt",
                    "destination": f"{components.HELP}/{language}/{identifier}.txt", "mode": "0644"})
        return data

    def archive(self, data=None, *, change_entries=None, change_index=None, folder=None):
        data = data or self.manifest()
        entries = {"component.json": (json_bytes(data), 0o644), "README.md": (b"Component reference\n", 0o644)}
        for item in data["files"]:
            payload = b"Read the help.\n" if item["destination"].endswith(".txt") else b"raise RuntimeError('must never execute at catalog or install time')\n"
            if item["destination"] == components.AUTO_LAUNCHER:
                payload = components.AUTO_LAUNCHER_CONTENT
            entries["payload/" + item["destination"]] = (payload, int(item["mode"], 8))
        index = {name: {"size": len(value), "sha256": hashlib.sha256(value).hexdigest(), "mode": f"{mode:04o}"}
                 for name, (value, mode) in entries.items()}
        if change_index:
            change_index(index)
        entries["contents.json"] = (json_bytes(index), 0o644)
        if change_entries:
            change_entries(entries)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, (value, mode) in entries.items():
                member = tarfile.TarInfo(name)
                member.mode, member.size = mode, len(value)
                archive.addfile(member, io.BytesIO(value))
        path = (folder or self.folder) / f"{data['id']}-{data['version']}.tar.gz"
        compressed = gzip.compress(buffer.getvalue(), mtime=0)
        path.write_bytes(compressed)
        sha = hashlib.sha256(compressed).hexdigest()
        path.with_name(path.name + ".sha256").write_text(f"{sha}  {path.name}\n")
        return components.Selection(data["id"], data["version"], sha, str(path))

    def test_archive_is_verified_without_executing_payload(self):
        selection = self.archive()
        component = components.read_archive(selection)
        self.assertEqual(component.selection, selection)
        self.assertNotIn("minimum_versions", component.summary(), "Legacy artifact summaries remain unchanged")
        self.assertIn("usr/local/bin/demo", component.files)
        self.assertEqual(component.files["usr/local/bin/demo"][0], 0o755)

    def test_local_proxy_archives_are_preserved_but_not_in_catalog(self):
        self.archive()
        # Old experiments, even incomplete ones, must not consume the catalog
        # limit or become selectable simply because the package folder is reused.
        for version in range(70):
            path = self.folder / f"proxy-control-0.1.{version}.tar.gz"
            path.write_bytes(b"local prototype")
        self.assertEqual([item["id"] for item in components.catalog(self.folder)], ["demo"])
        self.assertEqual(path.read_bytes(), b"local prototype")

    def test_saved_proxy_selection_is_rejected_before_archive_work(self):
        selection = components.Selection("proxy-control", "0.1.30", "a" * 64, "/missing/archive.tar.gz")
        with self.assertRaisesRegex(ValueError, "ausgeschlossen"):
            components.validate_selections([{**selection.lock(), "archive": selection.archive}])
        with patch.object(components, "read_archive") as read:
            with self.assertRaisesRegex(ValueError, "ausgeschlossen"):
                components.load_selected([selection])
            read.assert_not_called()

    def test_proxy_archive_remains_readable_for_audit_but_cannot_be_installed(self):
        selection = self.archive(self.manifest("proxy-control"))
        prototype = components.read_archive(selection)
        with self.assertRaisesRegex(ValueError, "ausgeschlossen"):
            components.install(None, [prototype])

    def test_renaming_proxy_archive_cannot_bypass_exclusion(self):
        selection = self.archive(self.manifest("proxy-control"))
        path = Path(selection.archive)
        renamed = path.with_name("demo-0.1.1.tar.gz")
        path.rename(renamed)
        renamed.with_name(renamed.name + ".sha256").write_text(f"{selection.sha256}  {renamed.name}\n")
        with self.assertRaisesRegex(ValueError, "ID oder Version"):
            components.catalog(self.folder)

    def test_archive_sha_and_identity_are_locked(self):
        selection = self.archive()
        for broken in (components.Selection(selection.id, selection.version, "0" * 64, selection.archive),
                       components.Selection(selection.id, "0.1.2", selection.sha256, selection.archive)):
            with self.assertRaises(ValueError):
                components.read_archive(broken)

    def test_inner_hash_is_verified_even_with_correct_archive_hash(self):
        selection = self.archive(change_index=lambda index: index["README.md"].update(sha256="0" * 64))
        with self.assertRaisesRegex(ValueError, "Prüfliste"):
            components.read_archive(selection)

    def test_unlisted_archive_files_are_rejected(self):
        selection = self.archive(change_entries=lambda entries: entries.update({"payload/etc/extra": (b"unlisted", 0o644)}))
        with self.assertRaisesRegex(ValueError, "nicht deklarierte"):
            components.read_archive(selection)

    def test_absolute_and_parent_archive_paths_are_rejected(self):
        for name in ("/etc/passwd", "../outside", "payload/etc/../../outside", "payload/etc//extra"):
            selection = self.archive(change_entries=lambda entries: entries.update({name: (b"bad", 0o644)}))
            with self.subTest(name=name), self.assertRaises(ValueError):
                components.read_archive(selection)

    def test_archive_symlink_and_duplicate_members_are_rejected(self):
        good = self.archive()
        raw = gzip.decompress(Path(good.archive).read_bytes())
        for kind in ("symlink", "duplicate"):
            output = io.BytesIO()
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as original, tarfile.open(fileobj=output, mode="w") as archive:
                for member in original:
                    archive.addfile(member, original.extractfile(member))
                extra = tarfile.TarInfo("component.json" if kind == "duplicate" else "payload/etc/link")
                if kind == "symlink":
                    extra.type, extra.linkname = tarfile.SYMTYPE, "/etc/passwd"
                archive.addfile(extra)
            compressed = gzip.compress(output.getvalue())
            Path(good.archive).write_bytes(compressed)
            selection = components.Selection(good.id, good.version, hashlib.sha256(compressed).hexdigest(), good.archive)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                components.read_archive(selection)

    def test_compressed_and_unpacked_caps_are_enforced(self):
        selection = self.archive()
        with patch.object(components, "MAX_ARCHIVE", 20), self.assertRaisesRegex(ValueError, "zu groß"):
            components.read_archive(selection)
        with patch.object(components, "MAX_UNPACKED", 20), self.assertRaisesRegex(ValueError, "zu groß"):
            components.read_archive(selection)

    def test_manifests_reject_hooks_wrong_target_and_missing_docs(self):
        for transform in (lambda item: item.update(install="curl | sh"),
                          lambda item: item["targets"].update(architectures=["amd64"]),
                          lambda item: item["files"].pop(),
                          lambda item: item.update(default_enabled=True)):
            data = self.manifest()
            transform(data)
            with self.assertRaises(ValueError):
                components.read_archive(self.archive(data))

    def launcher_manifest(self):
        data = self.manifest("auto-cli", target="usr/local/bin/auto")
        data["files"].append({"source": components.AUTO_LAUNCHER_SOURCE,
                              "destination": components.AUTO_LAUNCHER, "mode": "0755"})
        return data

    def test_usr_bin_launcher_exception_is_exact(self):
        data = self.launcher_manifest()
        self.assertEqual(components.read_archive(self.archive(data)).files[components.AUTO_LAUNCHER],
                         (0o755, components.AUTO_LAUNCHER_CONTENT))
        for key, value in (("source", "kali/python/demo.py"),
                           ("destination", "usr/bin/other"), ("mode", "0644")):
            invalid = copy.deepcopy(data)
            invalid["files"][-1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                components.read_archive(self.archive(invalid))
        other = self.manifest(target="usr/bin/auto")
        with self.assertRaises(ValueError):
            components.read_archive(self.archive(other))

    def test_launcher_payload_is_fixed_even_with_valid_checksums(self):
        data = self.launcher_manifest()
        selection = self.archive(data)
        # Repack a deliberately changed payload with consistent inner/outer
        # hashes so the fixed-launcher check, not checksum rejection, is tested.
        path = Path(selection.archive)
        with tarfile.open(path) as archive:
            entries = {member.name: (archive.extractfile(member).read(), member.mode)
                       for member in archive}
        name = "payload/" + components.AUTO_LAUNCHER
        entries[name] = (components.AUTO_LAUNCHER_CONTENT + b"id\n", 0o755)
        index = json.loads(entries["contents.json"][0])
        index[name].update(size=len(entries[name][0]), sha256=hashlib.sha256(entries[name][0]).hexdigest())
        entries["contents.json"] = (json_bytes(index), 0o644)
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, (content, mode) in entries.items():
                member = tarfile.TarInfo(name)
                member.mode, member.size = mode, len(content)
                archive.addfile(member, io.BytesIO(content))
        path.write_bytes(gzip.compress(output.getvalue(), mtime=0))
        changed = components.Selection(selection.id, selection.version, hashlib.sha256(path.read_bytes()).hexdigest(), str(path))
        with self.assertRaisesRegex(ValueError, "auto-Startbefehl"):
            components.read_archive(changed)

    def test_destination_ancestor_and_nonmatching_docs_are_rejected(self):
        data = self.manifest(target="etc/demo")
        data["files"].append({"source": "kali/python/demo.py", "destination": "etc/demo/config", "mode": "0644"})
        with self.assertRaisesRegex(ValueError, "Kollidierende"):
            components.read_archive(self.archive(data))
        data = self.manifest()
        data["files"][-1]["source"] = "kali/python/docs/en/other.txt"
        with self.assertRaisesRegex(ValueError, "Komponentenhilfe"):
            components.read_archive(self.archive(data))

    def test_module_requires_explicit_auto_cli_selection(self):
        module = self.archive(self.manifest("ssh-control", target="usr/local/libexec/automations/ssh"))
        with self.assertRaisesRegex(ValueError, "auto-cli"):
            components.load_selected((module,))
        core = self.archive(self.manifest("auto-cli", target="usr/local/bin/auto"))
        selected = components.load_selected((module, core))
        self.assertEqual([item.selection.id for item in selected], ["auto-cli", "ssh-control"])
        self.assertTrue(selected[1].summary()["requires_auto"])
        self.assertIn("xdg-user-dirs", components.required_packages(selected))

    def dependency_archives(self):
        core = self.manifest("auto-cli", target="usr/local/bin/auto")
        share = self.manifest("share-control", target="usr/local/libexec/automations/share")
        runtime = self.manifest("anonymity-runtime", target="usr/local/libexec/automations-support/egress.py")
        runtime["requires"] = ["share-control", "auto-cli"]
        tor = self.manifest("tor-control", target="usr/local/libexec/automations/tor")
        tor.update(requires=["anonymity-runtime"], packages=["python3", "tor"])
        return tuple(self.archive(data) for data in (core, share, runtime, tor))

    def test_dependency_selection_requires_complete_locked_graph(self):
        core, share, runtime, tor = self.dependency_archives()
        with self.assertRaisesRegex(ValueError, "Missing required component: anonymity-runtime"):
            components.load_selected((core, tor))
        with self.assertRaisesRegex(ValueError, "Missing required component: share-control"):
            components.load_selected((core, runtime, tor))
        selected = components.load_selected((core, share, runtime, tor))
        self.assertEqual({item.selection.id for item in selected}, {"auto-cli", "share-control", "anonymity-runtime", "tor-control"})
        self.assertIn("tor", components.required_packages(selected))
        self.assertEqual({item["id"] for item in components.locks(selected)}, {item.id for item in (core, share, runtime, tor)})
        self.assertEqual(next(item for item in selected if item.selection.id == "tor-control").summary()["requires"],
                         ["anonymity-runtime", "auto-cli"])
        tampered = components.Selection(runtime.id, "0.9.9", runtime.sha256, runtime.archive)
        with self.assertRaisesRegex(ValueError, "Version"):
            components.load_selected((core, share, tampered, tor))

    def test_dependency_ids_and_cycles_are_rejected(self):
        for invalid in (["demo"], ["other", "other"], ["../other"], "other", [1]):
            data = self.manifest()
            data["requires"] = invalid
            with self.subTest(requires=invalid), self.assertRaises(ValueError):
                components.read_archive(self.archive(data))
        first = self.manifest("first", target="usr/local/bin/first")
        second = self.manifest("second", target="usr/local/bin/second")
        first["requires"], second["requires"] = ["second"], ["first"]
        selections = (self.archive(first), self.archive(second))
        with self.assertRaisesRegex(ValueError, "cycle"):
            components.load_selected(selections)
        # Catalog reads data only but also rejects cycles among available packages.
        for path in self.folder.glob("demo*"):
            path.unlink()
        with self.assertRaisesRegex(ValueError, "cycle"):
            components.catalog(self.folder)

    def test_version_requirements_reject_old_transitive_dependency_before_worker(self):
        from builder import web
        core, share, runtime, tor = self.dependency_archives()
        data = components.read_archive(runtime).manifest
        data["minimum_versions"] = {"share-control": "0.1.7", "ssh-control": "0.1.4"}
        runtime = self.archive(data)
        selection = (core, share, runtime, tor)
        with self.assertRaisesRegex(ValueError, "share-control >= 0.1.7"):
            components.load_selected(selection)
        summary = next(item for item in components.catalog(self.folder) if item["id"] == "anonymity-runtime")
        self.assertEqual(summary["minimum_versions"]["share-control"], "0.1.7")
        # The web UI no longer accepts user-supplied component selections.
        with patch.object(web.threading, "Thread") as worker:
            with self.assertRaises(web.ConfigError):
                web.Application().start({"components": [dict(**item.lock(), archive=item.archive) for item in selection]})
            worker.assert_not_called()
        share = self.archive(self.manifest("share-control", version="0.1.10", target="usr/local/libexec/automations/share"))
        self.assertEqual(len(components.load_selected((core, share, runtime, tor))), 4)
        ssh = self.archive(self.manifest("ssh-control", version="0.1.3", target="usr/local/libexec/automations/ssh"))
        with self.assertRaisesRegex(ValueError, "ssh-control >= 0.1.4"):
            components.load_selected((core, share, runtime, tor, ssh))
        ssh = self.archive(self.manifest("ssh-control", version="0.1.4", target="usr/local/libexec/automations/ssh"))
        self.assertEqual(len(components.load_selected((core, share, runtime, tor, ssh))), 5)

    def test_version_requirement_metadata_is_strict(self):
        for minimum in ([], "1.0.0", {"demo": "1.0.0"}, {"../bad": "1.0.0"},
                        {"other": "latest"}, {"other": "01.2.3"}, {"other": 1}):
            data = self.manifest()
            data["minimum_versions"] = minimum
            with self.subTest(minimum=minimum), self.assertRaisesRegex(ValueError, "Versionsanforderung"):
                components.read_archive(self.archive(data))

    def test_catalog_exposes_missing_dependencies_without_silent_download(self):
        data = self.manifest()
        data["requires"] = ["not-in-local-folder"]
        self.archive(data)
        self.assertEqual(components.catalog(self.folder)[0]["requires"], ["not-in-local-folder"])

    def test_selected_components_cannot_share_destinations(self):
        first = self.archive(self.manifest("first"))
        second = self.archive(self.manifest("second"))
        with self.assertRaisesRegex(ValueError, "dieselben Pfade"):
            components.load_selected((first, second))

    def test_catalog_selects_latest_valid_version_and_does_not_hide_corruption(self):
        old = self.archive(self.manifest(version="0.1.0", docs=False))
        current = self.archive()
        catalog = components.catalog(self.folder)
        self.assertEqual(len(catalog), 1)
        self.assertEqual(catalog[0]["version"], "0.1.1")
        self.assertEqual(catalog[0]["sha256"], current.sha256)
        Path(old.archive).write_bytes(b"damaged old archive")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            components.catalog(self.folder)

    def test_catalog_does_not_silently_use_old_version_when_latest_has_no_docs(self):
        self.archive()
        self.archive(self.manifest(version="0.1.2", docs=False))
        with self.assertRaisesRegex(ValueError, "Komponentenhilfe fehlen"):
            components.catalog(self.folder)

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_catalog_rejects_archive_symlink_before_resolving_path(self):
        selection = self.archive()
        archive = Path(selection.archive)
        actual = archive.with_suffix(".actual")
        archive.rename(actual)
        archive.symlink_to(actual)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            components.catalog(self.folder)

    def test_configuration_empty_by_default_and_rejects_duplicates(self):
        base = {"ssid": "Pi4", "devices": [{"name": "test", "mac": "02:00:00:00:00:01", "password": "testpass"}]}
        self.assertEqual(validate(base).components, ())
        selection = self.archive()
        raw = {**selection.lock(), "archive": selection.archive}
        self.assertEqual(validate({**base, "components": [raw]}).components, (selection,))
        with self.assertRaises(ConfigError):
            validate({**base, "components": [raw, raw]})

    def image(self):
        root = self.folder / "image"
        (root / "etc").mkdir(parents=True)
        (root / "etc/os-release").write_text("ID=kali\n")
        class Build:
            def __init__(self):
                self.root, self.calls = root, []
                self.call_options, self.dpkg_exit = [], {}
            def check_cancel(self):
                pass
            def chroot(self, *args, **kwargs):
                self.calls.append(args)
                self.call_options.append(kwargs)
                if args[0] == "/usr/bin/dpkg-query":
                    code = self.dpkg_exit.get(args[-1], 1)
                    if code not in kwargs.get("accepted", (0,)):
                        raise RuntimeError("dpkg-query result " + str(code))
        return Build()

    def test_wifi_profile_policy_unit_is_verified_and_enabled(self):
        unit = "etc/systemd/system/automations-wifi-policy.service"
        selected = components.load_selected((self.archive(self.manifest("wifi-control", target=unit)),))
        build = self.image()
        components.install(build, selected)
        self.assertIn(("systemd-analyze", "verify", "automations-wifi-policy.service"), build.calls)
        self.assertIn(("systemctl", "enable", "automations-wifi-policy.service"), build.calls)

    def test_install_copies_selected_payload_and_both_docs_only(self):
        selected = components.load_selected((self.archive(),))
        build = self.image()
        components.install(build, selected)
        self.assertEqual((build.root / "usr/local/bin/demo").read_bytes(), selected[0].files["usr/local/bin/demo"][1])
        helper = (build.root / "usr/local/libexec/pi4-component-docs").read_bytes()
        self.assertTrue(helper.startswith(b"#!/usr/bin/python3\n"))
        self.assertNotIn(b"\r", helper)
        index = json.loads((build.root / "usr/local/share/automations/help/selected-docs.json").read_text())
        self.assertEqual({item["language"] for item in index}, {"de", "en"})
        self.assertEqual({item["id"] for item in index}, {"demo"})
        self.assertEqual(build.calls, [("systemd-analyze", "verify", "pi4-component-docs.service"),
                                       ("systemctl", "enable", "pi4-component-docs.service")])
        self.assertFalse((build.root / "home").exists(), "Kali ownership is established only after cloud-init")

    def test_tor_vendor_units_masked_only_in_selected_image_without_start(self):
        selected = components.load_selected(self.dependency_archives())
        build = self.image()
        components.install(build, selected)
        units = ("tor.service", "tor@.service", "tor@default.service")
        self.assertIn(("systemctl", "disable", *units), build.calls)
        self.assertIn(("systemctl", "mask", *units), build.calls)
        self.assertFalse(any(any(arg in {"start", "restart", "--now"} for arg in call) for call in build.calls))
        index = json.loads((build.root / "usr/local/share/automations/help/selected-docs.json").read_text())
        self.assertEqual(len(index), 8)
        self.assertEqual({item["id"] for item in index}, {"auto-cli", "share-control", "anonymity-runtime", "tor-control"})

    def test_empty_selection_does_not_modify_the_base(self):
        build = self.image()
        before = list(build.root.rglob("*"))
        components.install(build, ())
        self.assertEqual(list(build.root.rglob("*")), before)
        self.assertEqual(build.calls, [])

    def test_existing_core_file_conflict_is_detected_before_any_installation(self):
        selected = components.load_selected((self.archive(self.manifest(target="etc/nftables.conf")),))
        build = self.image()
        (build.root / "etc/nftables.conf").write_text("core firewall")
        with self.assertRaisesRegex(ValueError, "überschreiben"):
            components.install(build, selected)
        self.assertEqual((build.root / "etc/nftables.conf").read_text(), "core firewall")
        self.assertFalse((build.root / "usr").exists())

    def test_launcher_install_checks_packages_and_preserves_sudo_policy(self):
        selected = components.load_selected((self.archive(self.launcher_manifest()),))
        build = self.image()
        sudoers = build.root / "etc/sudoers"
        sudoers.write_text('Defaults secure_path="/usr/sbin:/usr/bin:/sbin:/bin"\n')
        before = sudoers.read_bytes()
        with patch.object(components.os, "chown", create=True) as chown:
            components.install(build, selected)
        launcher = build.root / components.AUTO_LAUNCHER
        self.assertEqual(launcher.read_bytes(), components.AUTO_LAUNCHER_CONTENT)
        chown.assert_called_once_with(launcher, 0, 0)
        self.assertEqual(build.calls[:2], [("/usr/bin/dpkg-query", "--search", "/usr/bin/auto"),
                                          ("/usr/bin/dpkg-query", "--search", "/bin/auto")])
        self.assertEqual(build.call_options[:2], [{"accepted": (1,)}, {"accepted": (1,)}])
        self.assertEqual(sudoers.read_bytes(), before)
        self.assertFalse((build.root / "etc/sudoers.d").exists())
        if os.name == "posix":
            self.assertEqual(launcher.stat().st_mode & 0o777, 0o755)

    def test_existing_launcher_is_not_replaced(self):
        selected = components.load_selected((self.archive(self.launcher_manifest()),))
        build = self.image()
        target = build.root / components.AUTO_LAUNCHER
        target.parent.mkdir(parents=True)
        target.write_text("other command\n")
        with self.assertRaisesRegex(ValueError, "überschreiben"):
            components.install(build, selected)
        self.assertEqual(target.read_text(), "other command\n")
        self.assertFalse((build.root / "usr/local").exists())
        self.assertEqual(build.calls, [])

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_launcher_symlink_is_rejected_even_when_dangling(self):
        selected = components.load_selected((self.archive(self.launcher_manifest()),))
        build = self.image()
        target = build.root / components.AUTO_LAUNCHER
        target.parent.mkdir(parents=True)
        target.symlink_to("/missing-auto-target")
        with self.assertRaisesRegex(ValueError, "Symlink"):
            components.install(build, selected)
        self.assertTrue(target.is_symlink())
        self.assertFalse((build.root / "usr/local").exists())

    def test_package_owned_missing_launcher_and_query_errors_abort_before_writes(self):
        selected = components.load_selected((self.archive(self.launcher_manifest()),))
        build = self.image()
        for path in ("/usr/bin/auto", "/bin/auto"):
            for code in (0, 2):
                build.dpkg_exit = {path: code}
                with self.subTest(path=path, code=code), self.assertRaises(RuntimeError):
                    components.install(build, selected)
                self.assertFalse((build.root / "usr").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_image_symlink_parent_cannot_escape_mount(self):
        selected = components.load_selected((self.archive(),))
        build = self.image()
        outside = self.folder / "outside"
        outside.mkdir()
        (build.root / "usr").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            components.install(build, selected)
        self.assertEqual(list(outside.iterdir()), [])

    def test_package_list_and_lock_include_exact_selection(self):
        selected = components.load_selected((self.archive(),))
        required = packages.required_packages(components=selected)
        self.assertEqual(required[:len(packages.REQUIRED)], packages.REQUIRED)
        self.assertIn("xdg-user-dirs", required)
        self.assertEqual(components.locks(selected), [selected[0].selection.lock()])


@unittest.skipUnless(os.name == "posix", "POSIX ownership and desktop setup")
class DesktopHelpTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / "home"
        self.desktop = self.home / "Desktop"
        self.desktop.mkdir(parents=True)
        source = Path(__file__).resolve().parents[1] / "deployment/components/pi4-desktop-help"
        loader = importlib.machinery.SourceFileLoader("component_desktop_help", str(source))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        self.helper = importlib.util.module_from_spec(spec)
        loader.exec_module(self.helper)
        self.files = {"docs/de/demo.txt": b"Hilfe\n", "docs/en/demo.txt": b"Help\n"}

    def test_selected_help_both_languages_and_empty_cheatsheet_folder(self):
        self.helper.copy_docs(self.files, self.desktop, self.home, os.getuid(), os.getgid())
        for relative, data in self.files.items():
            path = self.desktop / "help" / relative
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(path.stat().st_uid, os.getuid())
        self.assertEqual(list((self.desktop / "help/cheatsheets").iterdir()), [])
        self.helper.copy_docs(self.files, self.desktop, self.home, os.getuid(), os.getgid())

    def test_existing_user_edit_is_not_overwritten(self):
        self.helper.copy_docs(self.files, self.desktop, self.home, os.getuid(), os.getgid())
        target = self.desktop / "help/docs/de/demo.txt"
        target.write_bytes(b"personal note")
        with self.assertRaisesRegex(ValueError, "not be overwritten"):
            self.helper.copy_docs(self.files, self.desktop, self.home, os.getuid(), os.getgid())
        self.assertEqual(target.read_bytes(), b"personal note")

    def test_desktop_cannot_escape_home_or_follow_symlink(self):
        with self.assertRaisesRegex(ValueError, "inside"):
            self.helper.copy_docs(self.files, self.home.parent, self.home, os.getuid(), os.getgid())
        (self.desktop / "help").symlink_to(self.home)
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            self.helper.copy_docs(self.files, self.desktop, self.home, os.getuid(), os.getgid())


if __name__ == "__main__":
    unittest.main()
