"""Offline reference integrity and first-boot copy contracts; no examples execute."""
import copy
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

from builder import cheatsheets
from tools.check_cheatsheets import HEADERS, tool_info


REPO = Path(__file__).resolve().parents[1]
HELP = "usr/local/share/automations/help"
SAMPLES = {
    "00-start.txt": "GRUNDLAGEN: Eigene Labdateien verwenden.\n".encode("utf-8"),
    "demo.txt": "TOOL: demo – ausschließlich ein Textbeispiel\n  $ never-execute-me\n".encode("utf-8"),
}
BAD_TEXT = {
    "invalid-utf8": b"TOOL: \xff\n",
    "ansi": b"TOOL: \x1b[31mdemo\n",
    "crlf": b"TOOL: demo\r\n",
    "bare-cr": b"TOOL: de\rmo\n",
    "bom": b"\xef\xbb\xbfTOOL: demo\n",
    "nul-byte": b"TOOL: de\0mo\n",
    "empty": b" \n",
    "no-final-lf": b"TOOL: demo",
}


def digest(content):
    return hashlib.sha256(content).hexdigest()


def index_for(contents):
    return {"schema_version": 1, "language": "de", "files": [
        {"name": name, "sha256": digest(content)} for name, content in contents.items()
    ]}


def write_json(path, value):
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def duplicate_key_indexes(index):
    """Last values are valid, so merely accepting the last key cannot pass."""
    ordinary = json.dumps(index)
    top = ordinary.replace('"language": "de"', '"language": "en", "language": "de"', 1)
    nested = ordinary.replace('"name": "demo.txt"',
                              '"name": "wrong.txt", "name": "demo.txt"', 1)
    return {"top-level": top, "entry": nested}


def load_runtime():
    # The executable has no .py suffix, and imports pwd on POSIX only. Loading
    # it under a non-main name defines helpers without invoking first boot.
    loader = importlib.machinery.SourceFileLoader(
        "pi4_desktop_help_cheatsheet_tests", str(REPO / "deployment/components/pi4-desktop-help"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ExpandedToolStructureTests(unittest.TestCase):
    def sample(self):
        sections = ["TOOL: demo", "KATEGORIE: eigene Textfixture"]
        for header in HEADERS[2:-1]:
            sections.extend((header, "Eigener erklärender Fixturetext."))
        sections.extend(("QUELLEN:", "https://example.test/official-manual", "Geprüft: 2026-10-23"))
        return "\n".join(sections) + "\n"

    def inspect(self, content):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "demo.txt"
            path.write_text(content, encoding="utf-8", newline="\n")
            return tool_info(path)

    def test_extended_text_and_many_examples_have_no_artificial_upper_limit(self):
        examples = "\n".join("  # Erklärung des synthetischen Textbeispiels\n  $ printf '%s\\n' 'eigener Text'"
                             for _ in range(15))
        content = self.sample().replace("BEISPIELE:\n", "BEISPIELE:\n" + examples + "\n")
        content = content.replace("GRUNDLAGEN:\n", "GRUNDLAGEN:\n" + "Erklärende Textzeile.\n" * 100)
        self.assertEqual(len(self.inspect(content)["commands"]), 15)

    def test_old_brief_layout_without_learning_sections_is_rejected(self):
        content = self.sample().replace("GRUNDLAGEN:\n", "").replace("FORTGESCHRITTEN:\n", "")
        with self.assertRaisesRegex(ValueError, "Abschnitt"):
            self.inspect(content)

    def test_shell_commands_in_help_also_need_an_explanation(self):
        content = self.sample().replace("HILFE:\n", "HILFE:\n  $ never-execute-me\n")
        with self.assertRaisesRegex(ValueError, "ohne Erklärung"):
            self.inspect(content)


class BuilderCheatsheetTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="pi4-cheatsheets-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def collection(self, name="fixture", contents=None):
        root = self.root / name
        source = root / "cheatsheets"
        (source / "de").mkdir(parents=True)
        contents = SAMPLES.copy() if contents is None else contents
        for filename, body in contents.items():
            (source / "de" / filename).write_bytes(body)
        index = index_for(contents)
        write_json(source / "manifest.json", index)
        return root, source, index

    def symlink(self, target, link, *, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as error:
            self.skipTest("Host cannot create fixture symlinks: " + str(error))

    def test_valid_collection_is_an_exact_detached_snapshot(self):
        root, source, index = self.collection()
        files = cheatsheets.payload(root)
        expected = {HELP + "/cheatsheets/" + name: (0o644, content)
                    for name, content in SAMPLES.items()}
        expected_index = (json.dumps(index, sort_keys=True, indent=2) + "\n").encode("utf-8")
        expected[HELP + "/cheatsheets.json"] = (0o644, expected_index)
        self.assertEqual(files, expected)
        self.assertEqual(cheatsheets.summary(files), {
            "language": "de", "files": 2, "tools": 1,
            "index_sha256": digest(expected_index), "desktop_path": "help/cheatsheets"})
        (source / "de/demo.txt").write_bytes(b"changed after snapshot\n")
        self.assertEqual(files[HELP + "/cheatsheets/demo.txt"][1], SAMPLES["demo.txt"])

    def test_changed_content_is_rejected_without_updating_its_hash(self):
        root, source, _ = self.collection()
        (source / "de/demo.txt").write_bytes(b"altered\n")
        with self.assertRaises(ValueError):
            cheatsheets.payload(root)

    def test_invalid_text_is_rejected_even_when_its_hash_matches(self):
        for label, body in BAD_TEXT.items():
            with self.subTest(label=label):
                root, _, _ = self.collection(label, {"demo.txt": body})
                with self.assertRaises(ValueError):
                    cheatsheets.payload(root)

    def test_paths_and_duplicate_file_identities_are_rejected(self):
        for number, name in enumerate(("../demo.txt", "/demo.txt", "sub/demo.txt",
                                       "sub\\demo.txt", "demo..txt", "Demo.txt", "demo.py")):
            with self.subTest(name=name):
                root, source, index = self.collection("path-" + str(number))
                index["files"][1]["name"] = name
                write_json(source / "manifest.json", index)
                with self.assertRaises(ValueError):
                    cheatsheets.payload(root)
        root, source, index = self.collection("duplicate-entry")
        index["files"].append(copy.deepcopy(index["files"][1]))
        write_json(source / "manifest.json", index)
        with self.assertRaises(ValueError):
            cheatsheets.payload(root)

    def test_duplicate_json_keys_are_rejected_at_each_level(self):
        for label, text in duplicate_key_indexes(index_for(SAMPLES)).items():
            with self.subTest(level=label):
                root, source, _ = self.collection(label)
                (source / "manifest.json").write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    cheatsheets.payload(root)

    def test_manifest_schema_and_digest_are_strict(self):
        mutations = [lambda d: d.update(schema_version=True),
                     lambda d: d.update(language="en"),
                     lambda d: d.update(unknown="ignored?"),
                     lambda d: d.update(files=[]),
                     lambda d: d["files"][0].update(sha256="G" * 64),
                     lambda d: d["files"][0].update(extra=1)]
        for number, mutate in enumerate(mutations):
            with self.subTest(case=number):
                root, source, index = self.collection("schema-" + str(number))
                mutate(index)
                write_json(source / "manifest.json", index)
                with self.assertRaises(ValueError):
                    cheatsheets.payload(root)

    def test_missing_and_unlisted_files_or_directories_are_rejected(self):
        root, source, _ = self.collection("missing")
        (source / "de/demo.txt").unlink()
        with self.assertRaises(ValueError):
            cheatsheets.payload(root)
        for label, directory in (("unlisted-file", False), ("unlisted-directory", True)):
            with self.subTest(label=label):
                root, source, _ = self.collection(label)
                extra = source / "de/extra.txt"
                extra.mkdir() if directory else extra.write_bytes(b"unlisted\n")
                with self.assertRaises(ValueError):
                    cheatsheets.payload(root)

    def test_symlinked_manifest_directory_or_selected_file_is_rejected(self):
        for label in ("manifest", "language-directory", "source-directory", "file"):
            with self.subTest(label=label):
                root, source, _ = self.collection(label)
                original = {"manifest": source / "manifest.json",
                            "language-directory": source / "de",
                            "source-directory": source,
                            "file": source / "de/demo.txt"}[label]
                saved = original.with_name(original.name + ".original")
                directory = original.is_dir()
                original.rename(saved)
                self.symlink(saved, original, directory=directory)
                with self.assertRaises(ValueError):
                    cheatsheets.payload(root)

    def test_per_file_and_manifest_size_limits_are_enforced(self):
        root, _, _ = self.collection("oversize-sheet", {"demo.txt": b"x" * 65536 + b"\n"})
        with self.assertRaises(ValueError):
            cheatsheets.payload(root)
        root, source, _ = self.collection("oversize-index")
        with (source / "manifest.json").open("ab") as stream:
            stream.write(b" " * 262144)
        with self.assertRaises(ValueError):
            cheatsheets.payload(root)

    def test_real_collection_has_140_tools_five_guides_and_exact_payloads(self):
        files = cheatsheets.payload(REPO)
        index_bytes = files[HELP + "/cheatsheets.json"][1]
        index = json.loads(index_bytes)
        names = [entry["name"] for entry in index["files"]]
        guides = set(names) & cheatsheets.GUIDES
        self.assertEqual(len(names), 145)
        self.assertEqual(len(set(names)), 145)
        self.assertEqual(len(cheatsheets.GUIDES), 5)
        self.assertEqual(guides, cheatsheets.GUIDES)
        self.assertEqual(len(set(names) - cheatsheets.GUIDES), 140)
        self.assertEqual(cheatsheets.summary(files)["tools"], 140)
        self.assertEqual(len(files), 146)
        self.assertTrue({"find.txt", "ssh.txt", "radare2.txt", "nmap.txt"}.issubset(names))
        for entry in index["files"]:
            with self.subTest(name=entry["name"]):
                body = (REPO / "cheatsheets/de" / entry["name"]).read_bytes()
                self.assertEqual(files[HELP + "/cheatsheets/" + entry["name"]], (0o644, body))
                self.assertEqual(digest(body), entry["sha256"])

    def test_real_collection_topics_are_findable_without_knowing_a_tool_name(self):
        files = cheatsheets.payload(REPO)
        for name in ("03-begriffe.txt", "04-probleme.txt"):
            with self.subTest(guide=name):
                self.assertIn(name, cheatsheets.GUIDES)
                text = files[HELP + "/cheatsheets/" + name][1].decode("utf-8").casefold()
                for topic in ("dns", "zertifikat", "passwort"):
                    with self.subTest(guide=name, topic=topic):
                        self.assertIn(topic, text)
                # A word beginning with port, rather than a coincidental
                # substring in "Import", must support a beginner's search.
                self.assertRegex(text, r"\bport\w*\b")


@unittest.skipUnless(os.name == "posix", "Image manifest finalization is a POSIX worker contract")
class ImageManifestCheatsheetSnapshotTests(unittest.TestCase):
    def test_finish_image_records_captured_snapshot_without_rereading_sources(self):
        from builder.config import validate
        from builder.image import Build

        configuration = validate({"ssid": "Pi4", "devices": [
            {"name": "fixture", "mac": "02:11:22:33:44:55", "password": "11111111"}]})
        snapshot = {"language": "de", "files": 145, "tools": 140,
                    "index_sha256": digest(b"captured index before installation\n"),
                    "desktop_path": "help/cheatsheets"}
        original_snapshot = copy.deepcopy(snapshot)
        compressed = b"synthetic compression output; no real image commands\n"
        with tempfile.TemporaryDirectory(prefix="pi4-help-manifest-") as temporary:
            folder = Path(temporary).resolve()
            disk = folder / "fixture.img"
            disk.write_bytes(b"an ordinary small fixture, not a disk image\n")
            for captured in (True, False):
                with self.subTest(snapshot_supplied=captured):
                    output = folder / ("with-snapshot" if captured else "default")
                    output.mkdir()
                    result = output / "pi4-wlan.img.xz"
                    build = Build(folder / "unused-cancel")

                    def fake_compress(input_path, partial):
                        self.assertEqual(input_path, disk)
                        partial.write_bytes(compressed)

                    with (patch.object(build, "compress", side_effect=fake_compress) as compress,
                          patch.object(build, "hash_file", return_value=digest(compressed)) as hash_file,
                          patch.object(build, "progress") as progress,
                          patch.object(build, "run", side_effect=AssertionError("No image commands allowed")),
                          patch.object(cheatsheets, "payload", side_effect=AssertionError("Do not rescan sources")) as rescan):
                        kwargs = {"desktop_help": snapshot} if captured else {}
                        build.finish_image(disk, output, result, configuration, "python3=3.12.0\n", **kwargs)
                        compress.assert_called_once()
                        hash_file.assert_called_once()
                        self.assertEqual(progress.call_args.args[0], 78)
                        rescan.assert_not_called()
                    manifest = json.loads((output / "manifest.json").read_text())
                    if captured:
                        self.assertEqual(manifest["desktop_help"], original_snapshot)
                    else:
                        self.assertNotIn("desktop_help", manifest)
                    self.assertEqual(manifest["output_sha256"], digest(compressed))
                    self.assertEqual(result.read_bytes(), compressed)
                    self.assertFalse((output / "pi4-wlan.img.xz.partial").exists())
            self.assertEqual(snapshot, original_snapshot)


@unittest.skipUnless(os.name == "posix", "Desktop owner/mode/link contract requires POSIX")
class DesktopCheatsheetCopyTests(unittest.TestCase):
    def setUp(self):
        self.runtime = load_runtime()
        self.temporary = tempfile.TemporaryDirectory(prefix="pi4-desktop-help-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)
        self.desktop = self.home / "Desktop"
        self.desktop.mkdir(mode=0o755)
        self.uid, self.gid = os.getuid(), os.getgid()
        self.files = {"docs/de/demo.txt": b"Deutsche Hilfe\n",
                      "docs/en/demo.txt": b"English help\n",
                      "cheatsheets/demo.txt": SAMPLES["demo.txt"]}

    def copy(self):
        self.runtime.copy_docs(self.files, self.desktop, self.home, self.uid, self.gid)

    def test_copy_preserves_exact_bytes_owner_modes_and_is_idempotent(self):
        self.copy()
        self.copy()
        for relative, content in self.files.items():
            target = self.desktop / "help" / relative
            self.assertEqual(target.read_bytes(), content)
            info = target.stat()
            self.assertEqual(info.st_uid, self.uid)
            self.assertEqual(info.st_gid, self.gid)
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o644)
        self.assertEqual(list((self.desktop / "help").rglob(".component-help-*")), [])

    def test_user_edited_desktop_file_is_not_overwritten(self):
        self.copy()
        target = self.desktop / "help/cheatsheets/demo.txt"
        edited = b"My own additional notes\n"
        target.write_bytes(edited)
        with self.assertRaisesRegex(ValueError, "will not be overwritten"):
            self.copy()
        self.assertEqual(target.read_bytes(), edited)

    def test_target_symlink_cannot_replace_another_home_file(self):
        self.copy()
        outside = self.home / "keep.txt"
        outside.write_bytes(b"keep this\n")
        target = self.desktop / "help/cheatsheets/demo.txt"
        target.unlink()
        target.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.copy()
        self.assertTrue(target.is_symlink())
        self.assertEqual(outside.read_bytes(), b"keep this\n")

    def test_desktop_outside_home_or_via_symlink_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            self.runtime.copy_docs(self.files, outside, self.home, self.uid, self.gid)
        linked = self.home / "LinkedDesktop"
        linked.symlink_to(self.desktop, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.runtime.copy_docs(self.files, linked, self.home, self.uid, self.gid)
        self.assertFalse((outside / "help").exists())

    def test_exclusive_final_link_preserves_a_concurrent_user_file(self):
        target = self.desktop / "help/cheatsheets/demo.txt"
        original_link = self.runtime.os.link

        def insert_competing_file(source, destination, **kwargs):
            if Path(destination) == target:
                target.write_bytes(b"Concurrent user notes\n")
            return original_link(source, destination, **kwargs)

        with patch.object(self.runtime.os, "link", side_effect=insert_competing_file):
            with self.assertRaises(FileExistsError):
                self.copy()
        self.assertEqual(target.read_bytes(), b"Concurrent user notes\n")
        self.assertEqual(list((self.desktop / "help").rglob(".component-help-*")), [])


@unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os, "geteuid")
                     and os.geteuid() == 0, "Source path ownership checks require Linux root")
class RootOwnedCheatsheetSourceTests(unittest.TestCase):
    def setUp(self):
        import pwd
        self.runtime = load_runtime()
        # /tmp intentionally fails the production parent-permission check.
        # These are private owned fixtures below the root account's safe home.
        root_home = Path(pwd.getpwuid(0).pw_dir).resolve()
        self.runtime.check_path(root_home, 0)
        self.temporary = tempfile.TemporaryDirectory(prefix=".pi4-help-source-", dir=root_home)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def collection(self, label="fixture", contents=None):
        source = self.root / label
        (source / "cheatsheets").mkdir(parents=True)
        contents = SAMPLES.copy() if contents is None else contents
        for name, body in contents.items():
            (source / "cheatsheets" / name).write_bytes(body)
        index = index_for(contents)
        write_json(source / "cheatsheets.json", index)
        return source, index

    def test_valid_root_owned_sources_are_read_without_commands(self):
        source, _ = self.collection()
        self.assertEqual(self.runtime.verified_cheatsheets(source),
                         {"cheatsheets/" + name: body for name, body in SAMPLES.items()})

    def test_hash_change_or_missing_file_is_rejected(self):
        for label in ("changed", "missing"):
            with self.subTest(label=label):
                source, _ = self.collection(label)
                path = source / "cheatsheets/demo.txt"
                if label == "changed":
                    path.write_bytes(b"changed\n")
                else:
                    path.unlink()
                with self.assertRaises((ValueError, OSError)):
                    self.runtime.verified_cheatsheets(source)

    def test_invalid_text_is_rejected_even_with_matching_hash(self):
        for label, body in BAD_TEXT.items():
            with self.subTest(label=label):
                source, _ = self.collection(label, {"demo.txt": body})
                with self.assertRaises(ValueError):
                    self.runtime.verified_cheatsheets(source)

    def test_duplicate_json_keys_are_rejected_at_each_level(self):
        for label, text in duplicate_key_indexes(index_for(SAMPLES)).items():
            with self.subTest(level=label):
                source, _ = self.collection(label)
                (source / "cheatsheets.json").write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.runtime.verified_cheatsheets(source)

    def test_invalid_relative_paths_and_duplicate_entries_are_rejected(self):
        for number, name in enumerate(("../demo.txt", "/demo.txt", "nested/demo.txt", "demo..txt")):
            with self.subTest(name=name):
                source, index = self.collection("path-" + str(number))
                index["files"][1]["name"] = name
                write_json(source / "cheatsheets.json", index)
                with self.assertRaises(ValueError):
                    self.runtime.verified_cheatsheets(source)
        source, index = self.collection("duplicate-entry")
        index["files"].append(copy.deepcopy(index["files"][1]))
        write_json(source / "cheatsheets.json", index)
        with self.assertRaises(ValueError):
            self.runtime.verified_cheatsheets(source)

    def test_unlisted_files_directories_and_symlinks_are_rejected(self):
        for label in ("extra-file", "extra-directory", "extra-symlink"):
            with self.subTest(label=label):
                source, _ = self.collection(label)
                path = source / "cheatsheets/unlisted.txt"
                if label == "extra-directory":
                    path.mkdir()
                elif label == "extra-symlink":
                    path.symlink_to(source / "cheatsheets/demo.txt")
                else:
                    path.write_bytes(b"unlisted\n")
                with self.assertRaises(ValueError):
                    self.runtime.verified_cheatsheets(source)

    def test_unsafe_ownership_permissions_and_links_are_rejected(self):
        for label in ("wrong-owner", "writable-file", "writable-parent", "linked-index", "linked-file"):
            with self.subTest(label=label):
                source, _ = self.collection(label)
                path = source / "cheatsheets/demo.txt"
                if label == "wrong-owner":
                    os.chown(path, 65534, -1)
                elif label == "writable-file":
                    path.chmod(0o666)
                elif label == "writable-parent":
                    path.parent.chmod(0o777)
                else:
                    if label == "linked-index":
                        path = source / "cheatsheets.json"
                    saved = source / (path.name + ".saved")
                    path.rename(saved)
                    path.symlink_to(saved)
                with self.assertRaises(ValueError):
                    self.runtime.verified_cheatsheets(source)

    def test_real_collection_and_bilingual_help_survive_the_desktop_boundary(self):
        source = self.root / "installed-help"
        source.mkdir()
        for path, (mode, body) in cheatsheets.payload(REPO).items():
            relative = Path(path).relative_to(HELP)
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            target.chmod(mode)
        docs = []
        for language, body in (("de", b"Deutsche Komponentenhilfe\n"),
                               ("en", b"English component help\n")):
            path = source / "docs" / language / "demo.txt"
            path.parent.mkdir(parents=True)
            path.write_bytes(body)
            docs.append({"id": "demo", "language": language, "sha256": digest(body)})
        write_json(source / "selected-docs.json", docs)
        files = self.runtime.verified_docs(source)
        self.assertEqual(len(files), 147)
        home = self.root / "kali-home"
        desktop = home / "Desktop"
        desktop.mkdir(parents=True, mode=0o755)
        self.runtime.copy_docs(files, desktop, home, 0, os.getgid())
        self.assertEqual(len(list((desktop / "help/cheatsheets").glob("*.txt"))), 145)
        self.assertEqual((desktop / "help/docs/en/demo.txt").read_bytes(), b"English component help\n")
        target = desktop / "help/cheatsheets/find.txt"
        target.write_bytes(b"My additional find notes\n")
        with self.assertRaisesRegex(ValueError, "will not be overwritten"):
            self.runtime.copy_docs(files, desktop, home, 0, os.getgid())
        self.assertEqual(target.read_bytes(), b"My additional find notes\n")


if __name__ == "__main__":
    unittest.main()
