"""Native FAT checks on disposable files; no physical device or Kali execution."""
from contextlib import redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from builder.image import Build, Cancelled
from builder.fan import persist_boot


NATIVE = os.name == "posix" and all(shutil.which(tool) for tool in ("fsck.fat", "mkfs.fat"))


@unittest.skipUnless(NATIVE, "Native Linux dosfstools required")
class FatStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template_dir = tempfile.TemporaryDirectory(prefix="pi4-fat-template-")
        cls.template = Path(cls.template_dir.name) / "clean.img"
        with cls.template.open("xb") as handle:
            handle.truncate(64 * 1024**2)
        subprocess.run(["mkfs.fat", "-F", "32", "-S", "512", "-s", "1", str(cls.template)],
                       check=True, capture_output=True)
        subprocess.run(["fsck.fat", "-n", str(cls.template)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.template_dir.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="pi4-fat-case-")
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.disk = self.work / "working.img"
        self.offset = 2048 * 512
        self.length = self.template.stat().st_size
        self.partition = {"start": 2048, "size": self.length // 512, "type": "c"}
        self.prefix = b"outside FAT: partition table and prefix stay unchanged\n"
        self.tail = b"outside FAT: root partition stays unchanged\n"
        with self.disk.open("xb") as out, self.template.open("rb") as source:
            out.write(self.prefix)
            out.seek(self.offset)
            shutil.copyfileobj(source, out)
            out.write(self.tail)
            out.truncate((out.tell() + 511) // 512 * 512)
        with self.disk.open("rb") as source:
            source.seek(self.offset)
            self.boot = source.read(512)
        self.backup = int.from_bytes(self.boot[50:52], "little") * 512
        self.build = Build(self.work / "cancel")
        self.build.log = io.StringIO()

    def write_byte(self, relative, value):
        with self.disk.open("r+b") as handle:
            handle.seek(self.offset + relative)
            handle.write(bytes([value]))

    def check(self):
        self.build.normalize_boot_state(self.disk, self.work, self.partition, 512)

    def bytes_hash(self):
        return hashlib.sha256(self.disk.read_bytes()).hexdigest()

    def assert_native_clean(self):
        with tempfile.TemporaryDirectory(dir=self.work) as temporary:
            part = Path(temporary) / "checked.img"
            with self.disk.open("rb") as source, part.open("xb") as target:
                source.seek(self.offset)
                target.write(source.read(self.length))
            p = subprocess.run(["fsck.fat", "-n", str(part)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_clean_filesystem_is_byte_identical(self):
        before = self.bytes_hash()
        self.check()
        self.assertEqual(self.bytes_hash(), before)
        self.assertEqual(self.build.log.getvalue(), "")
        self.assert_native_clean()

    def test_primary_backup_and_both_dirty_states_change_only_those_bytes(self):
        for primary, backup in ((1, 0), (0, 1), (1, 1)):
            with self.subTest(primary=primary, backup=backup):
                self.write_byte(65, primary)
                self.write_byte(self.backup + 65, backup)
                before = self.disk.read_bytes()
                self.check()
                after = self.disk.read_bytes()
                changes = {i for i, (a, b) in enumerate(zip(before, after)) if a != b}
                expected = {self.offset + relative for relative, flag in
                            ((65, primary), (self.backup + 65, backup)) if flag}
                self.assertEqual(changes, expected)
                self.assertEqual(len(before), len(after))
                self.assert_native_clean()
                self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["working.img"])

    def test_lost_allocated_cluster_is_rejected_without_touching_working_image(self):
        self.write_byte(65, 1)
        reserved = int.from_bytes(self.boot[14:16], "little") * 512
        fat_bytes = int.from_bytes(self.boot[36:40], "little") * 512
        with self.disk.open("r+b") as handle:
            for fat in range(self.boot[16]):
                handle.seek(self.offset + reserved + fat * fat_bytes + 3 * 4)
                handle.write(struct.pack("<I", 0x0fffffff))
        before = self.bytes_hash()
        with self.assertRaisesRegex(RuntimeError, "fsck.fat.*Code 1"):
            self.check()
        self.assertEqual(self.bytes_hash(), before)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["working.img"])

    def test_non_state_backup_difference_is_rejected_unchanged(self):
        self.write_byte(65, 1)
        self.write_byte(self.backup + 3, self.boot[3] ^ 1)
        before = self.bytes_hash()
        with self.assertRaisesRegex(RuntimeError, "außerhalb der Statusmarkierung"):
            self.check()
        self.assertEqual(self.bytes_hash(), before)

    def test_unknown_state_bits_are_not_cleared(self):
        self.write_byte(65, 3)
        before = self.bytes_hash()
        with self.assertRaisesRegex(RuntimeError, "Statusmarkierung"):
            self.check()
        self.assertEqual(self.bytes_hash(), before)

    def test_invalid_backup_pointer_is_rejected_unchanged(self):
        self.write_byte(65, 1)
        self.write_byte(50, 0)
        self.write_byte(51, 0)
        before = self.bytes_hash()
        with self.assertRaisesRegex(RuntimeError, "Unerwarteter FAT32-Bootsektor"):
            self.check()
        self.assertEqual(self.bytes_hash(), before)

    def test_attached_mapping_or_wrong_path_or_partition_is_rejected(self):
        before = self.bytes_hash()
        self.build.loop = "/dev/simulated-loop"
        with self.assertRaisesRegex(RuntimeError, "ausgehängte"):
            self.check()
        self.build.loop = None
        for path, partition, sector in ((self.work / "other.img", self.partition, 512),
                                        (self.disk, dict(self.partition, type="83"), 512),
                                        (self.disk, dict(self.partition, start=-1), 512),
                                        (self.disk, self.partition, 4096)):
            with self.subTest(path=path, partition=partition, sector=sector):
                with self.assertRaisesRegex(RuntimeError, "ausgehängte"):
                    self.build.normalize_boot_state(path, self.work, partition, sector)
        with self.assertRaisesRegex(RuntimeError, "außerhalb"):
            self.build.normalize_boot_state(self.disk, self.work, dict(self.partition, size=2**31), 512)
        self.assertEqual(self.bytes_hash(), before)

    def test_cancellation_before_commit_preserves_original_and_removes_candidate(self):
        self.write_byte(65, 1)
        before = self.bytes_hash()
        actual = self.build.run

        def cancel_after_check(args, **kwargs):
            result = actual(args, **kwargs)
            self.build.cancel_file.touch()
            return result

        with patch.object(self.build, "run", side_effect=cancel_after_check):
            with self.assertRaises(Cancelled):
                self.check()
        self.assertEqual(self.bytes_hash(), before)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["cancel", "working.img"])

    def test_changed_boot_sector_after_candidate_check_is_rejected_before_flag_write(self):
        self.write_byte(65, 1)
        actual = self.build.run

        def concurrent_change(args, **kwargs):
            result = actual(args, **kwargs)
            self.write_byte(3, self.boot[3] ^ 1)
            return result

        with patch.object(self.build, "run", side_effect=concurrent_change):
            with self.assertRaisesRegex(RuntimeError, "während der Prüfung verändert"):
                self.check()
        with self.disk.open("rb") as source:
            source.seek(self.offset + 65)
            self.assertEqual(source.read(1), b"\x01")

    @unittest.skipUnless(os.name == "posix" and os.geteuid() == 0
                         and all(shutil.which(t) for t in ("losetup", "mount", "umount", "blockdev")),
                         "Root loop/mount integration")
    def test_real_unmount_normalization_fresh_readonly_remount_and_file_contents(self):
        # Complete disposable MBR disk; no production image or physical device.
        with self.disk.open("r+b") as handle:
            mbr = bytearray(512)
            mbr[446 + 4] = 0x0c
            struct.pack_into("<II", mbr, 446 + 8, 2048, self.length // 512)
            mbr[510:512] = b"\x55\xaa"
            handle.seek(0)
            handle.write(mbr)
        destination = self.work / "boot"
        destination.mkdir()
        loop = subprocess.check_output(["losetup", "--find", "--show", "--partscan", str(self.disk)],
                                       text=True).strip()
        mounted = False
        try:
            subprocess.run(["mount", loop + "p1", str(destination)], check=True, capture_output=True)
            mounted = True
            persist_boot(destination, "fixture config\n", "fixture cmdline\n")
            subprocess.run(["sync", "-f", str(destination)], check=True)
            subprocess.run(["umount", str(destination)], check=True, capture_output=True)
            mounted = False
            subprocess.run(["blockdev", "--flushbufs", loop], check=True)
        finally:
            if mounted:
                subprocess.run(["umount", str(destination)], check=True)
            subprocess.run(["losetup", "--detach", loop], check=True)
        # Reproduce the reported leftover primary dirty state after clean detach.
        self.write_byte(65, 1)
        self.check()
        with redirect_stdout(io.StringIO()):
            self.build.verify_boot_files(self.disk,
                {"config.txt": b"fixture config\n", "cmdline.txt": b"fixture cmdline\n"}, self.work)
        self.assertIsNone(self.build.loop)
        self.assertFalse(subprocess.check_output(["losetup", "--associated", str(self.disk)], text=True).strip())
        self.assert_native_clean()


if __name__ == "__main__":
    unittest.main()
