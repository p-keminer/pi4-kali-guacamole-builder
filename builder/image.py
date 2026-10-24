"""Linux-only offline image modification. Invoked locally or inside WSL2."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from .config import validate
from .network import prepare_base, prepare_ssh_alias, prepare_unused_sslh_generator, render
from . import packages as package_bundle
from . import remote
from . import wifi_driver
from . import keyboard
from . import hostname
from . import components as optional_components
from . import fan
from . import tor_provider

REPO = Path(__file__).resolve().parent.parent
BASE = json.loads((REPO / "base-image.json").read_text())


class Cancelled(Exception):
    pass


class Build:
    def __init__(self, cancel_file):
        self.cancel_file = Path(cancel_file)
        self.percent = 0
        self.root = None
        self.boot = None
        self.log = None
        self.loop = None
        self.cleanup_error = None

    def error_message(self, error):
        message = str(error)
        if self.cleanup_error is not None and self.cleanup_error is not error:
            message += "\n\nAufräumen fehlgeschlagen: " + str(self.cleanup_error)
        return message

    @contextmanager
    def workspace(self, base):
        work = Path(tempfile.mkdtemp(prefix="image-", dir=base))
        try:
            yield work
        finally:
            # Never recurse into a mount after a failed unmount, including /dev.
            mountpoints = [line.split()[4].replace("\\040", " ")
                           for line in Path("/proc/self/mountinfo").read_text().splitlines()]
            if self.loop or any(p == str(work) or p.startswith(str(work) + "/") for p in mountpoints):
                print(json.dumps({"cleanup_required": str(work)}), flush=True)
            else:
                shutil.rmtree(work)

    def check_cancel(self):
        if self.cancel_file.exists():
            raise Cancelled("Build abgebrochen.")

    def progress(self, percent, message):
        self.percent = max(self.percent, percent)
        print(json.dumps({"percent": self.percent, "message": message}, ensure_ascii=False), flush=True)

    def run(self, args, *, input_text=None, accepted=(0,), cancellable=True):
        if cancellable:
            self.check_cancel()
        # Capture output in a temporary file: apt must not deadlock on a full pipe.
        with tempfile.TemporaryFile() as output:
            proc = subprocess.Popen(args, stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                                    stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                if input_text is not None:
                    proc.stdin.write(input_text.encode())
                    proc.stdin.close()
                while proc.poll() is None:
                    if cancellable:
                        self.check_cancel()
                    time.sleep(.2)
            except BaseException:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                raise
            output.seek(0)
            text = output.read().decode(errors="replace")
        if self.log:
            self.log.write(text)
            self.log.flush()
        if proc.returncode not in accepted:
            raise RuntimeError(f"{Path(args[0]).name} fehlgeschlagen (Code {proc.returncode}).\n" + text[-2500:])
        return text

    def chroot(self, *args, **kwargs):
        return self.run(["chroot", str(self.root), *args], **kwargs)

    def compress(self, disk, partial):
        """Use two native xz workers with bounded input buffering."""
        with disk.open("rb") as source, partial.open("wb") as target, tempfile.TemporaryFile() as errors:
            proc = subprocess.Popen(["xz", "--threads=2", "-1", "--stdout"],
                                    stdin=subprocess.PIPE, stdout=target, stderr=errors,
                                    start_new_session=True)
            try:
                last = 78
                while block := source.read(4 * 1024 * 1024):
                    self.check_cancel()
                    proc.stdin.write(block)
                    percent = min(95, 78 + int(17 * source.tell() / disk.stat().st_size))
                    if percent > last:
                        last = percent
                        self.progress(percent, "Fertiges Image komprimieren")
                proc.stdin.close()
                while proc.poll() is None:
                    self.check_cancel()
                    time.sleep(.2)
            except BaseException as error:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                if isinstance(error, BrokenPipeError):
                    errors.seek(0)
                    detail = errors.read().decode(errors="replace")[-1200:]
                    raise RuntimeError("Imagekompression fehlgeschlagen: " + detail) from error
                raise
            finally:
                if not proc.stdin.closed:
                    try:
                        proc.stdin.close()
                    except BrokenPipeError:
                        pass
            if proc.returncode:
                errors.seek(0)
                raise RuntimeError("Imagekompression fehlgeschlagen: " + errors.read().decode(errors="replace")[-1200:])

    def hash_file(self, path, percent, message):
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while block := handle.read(4 * 1024 * 1024):
                self.check_cancel()
                digest.update(block)
        self.progress(percent, message)
        return digest.hexdigest()

    def write(self, relative, content, mode=0o644):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        # All destinations are fixed project paths in our verified, mounted copy.
        if path.is_symlink():
            path.unlink()
        path.write_text(content, encoding="utf-8")
        path.chmod(mode)

    def verify_boot_files(self, disk, expected, work):
        """Check persisted boot bytes through a fresh, read-only loop mapping."""
        destination = work / "boot-verify"
        destination.mkdir()
        loop, mounted = None, False
        try:
            loop = self.run(["losetup", "--find", "--show", "--read-only", "--partscan", str(disk)],
                            cancellable=False).strip()
            self.loop = loop
            for _ in range(50):
                if Path(loop + "p1").exists():
                    break
                self.check_cancel()
                time.sleep(.1)
            self.run(["fsck.fat", "-n", loop + "p1"])
            self.run(["mount", "-o", "ro", loop + "p1", str(destination)], cancellable=False)
            mounted = True
            self.check_cancel()
            if any((destination / name).read_bytes() != content for name, content in expected.items()):
                raise RuntimeError("Bootdateien wurden nicht dauerhaft ins Image geschrieben; kein Ausgabeimage erstellt.")
        finally:
            if mounted:
                self.run(["umount", str(destination)], cancellable=False)
            if loop:
                self.run(["losetup", "--detach", loop], cancellable=False)
                self.loop = None
        self.progress(76, "Bootdateien nach erneutem Einhängen geprüft")

    def normalize_boot_state(self, disk, work, partition, sector):
        """Clear only FAT32 state bit 0, after checking a disposable candidate.

        The source image is never passed here. All writable mounts and the loop
        mapping of working.img have already been removed. No general fsck repair
        is allowed: any other inconsistency must still stop image publication.
        """
        disk, work = Path(disk), Path(work)
        if (disk != work / "working.img" or disk.is_symlink() or not disk.is_file()
                or self.loop or sector != 512 or partition.get("type") not in ("b", "c")
                or type(partition.get("start")) is not int
                or type(partition.get("size")) is not int
                or partition["start"] <= 0 or partition["size"] <= 0):
            raise RuntimeError("Keine gültige ausgehängte FAT32-Arbeitskopie.")
        offset, length = partition["start"] * sector, partition["size"] * sector
        if offset + length > disk.stat().st_size:
            raise RuntimeError("FAT32-Partition liegt außerhalb der Arbeitskopie.")
        with disk.open("rb") as source:
            source.seek(offset)
            primary = source.read(sector)
            # This builder supports only the pinned FAT32 boot layout. Reject
            # other geometries rather than interpreting another byte as state.
            backup_sector = int.from_bytes(primary[50:52], "little")
            reserved = int.from_bytes(primary[14:16], "little")
            if (primary[510:512] != b"\x55\xaa"
                    or int.from_bytes(primary[11:13], "little") != sector
                    or primary[16] not in (1, 2)
                    or primary[17:19] != b"\0\0" or primary[22:24] != b"\0\0"
                    or not int.from_bytes(primary[36:40], "little")
                    or not 0 < backup_sector < reserved
                    or reserved * sector > length):
                raise RuntimeError("Unerwarteter FAT32-Bootsektor; keine Statuskorrektur.")
            source.seek(offset + backup_sector * sector)
            backup = source.read(sector)
        if (len(backup) != sector or primary[65] not in (0, 1)
                or backup[65] not in (0, 1)
                or primary[:65] + primary[66:] != backup[:65] + backup[66:]):
            raise RuntimeError("FAT32-Bootsektoren unterscheiden sich außerhalb der Statusmarkierung.")
        changes = [(relative, old) for relative, old in
                   ((65, primary[65]), (backup_sector * sector + 65, backup[65])) if old == 1]
        if not changes:
            return
        self.check_cancel()
        # Check the entire partition with only these candidate bytes cleared.
        # If a lost cluster, invalid chain, FSInfo or any other issue exists,
        # fsck -n fails before a single byte of working.img is changed.
        with tempfile.TemporaryDirectory(prefix="fat-state-", dir=work) as temporary:
            candidate = Path(temporary) / "candidate.img"
            with disk.open("rb") as source, candidate.open("xb") as target:
                os.fchmod(target.fileno(), 0o600)
                source.seek(offset)
                remaining = length
                while remaining:
                    self.check_cancel()
                    block = source.read(min(remaining, 4 * 1024**2))
                    if not block:
                        raise RuntimeError("FAT32-Arbeitskopie wurde beim Lesen verkürzt.")
                    target.write(block)
                    remaining -= len(block)
            with candidate.open("r+b") as target:
                for relative, _ in changes:
                    target.seek(relative)
                    target.write(b"\0")
            self.run(["fsck.fat", "-n", str(candidate)])
            self.check_cancel()
            with disk.open("r+b") as target:
                # Confirm both complete sectors again, before the first write.
                for relative, expected in ((0, primary), (backup_sector * sector, backup)):
                    target.seek(offset + relative)
                    if target.read(sector) != expected:
                        raise RuntimeError("FAT32-Arbeitskopie wurde während der Prüfung verändert.")
                for relative, _ in changes:
                    target.seek(offset + relative)
                    target.write(b"\0")
                target.flush()
                os.fsync(target.fileno())
        if self.log:
            self.log.write("FAT32: nur Dirty-Statusbit nach sauberer vollständiger Kandidatenprüfung gelöscht; "
                           "Partitionsoffsets " + ", ".join(str(item[0]) for item in changes) + ".\n")
            self.log.flush()

    def execute(self, image, output_dir, configuration=None, *, packages=None, download_only=False, include_remote=False, components=()):
        if download_only:
            output_dir = output_dir.resolve()
            output_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".packages-", dir=output_dir) as staging:
                return self._execute(image, output_dir, configuration, download_only=True,
                                     staging=Path(staging), include_remote=include_remote, components=components)
        return self._execute(image, output_dir, configuration, packages=packages)

    def _execute(self, image, output_dir, configuration, *, packages=None, download_only=False, staging=None, include_remote=False, components=()):
        if os.name != "posix" or os.geteuid() != 0:
            raise RuntimeError("Imagebearbeitung benötigt Linux mit Rootrechten (unter Windows: WSL2).")
        for tool in ("losetup", "sfdisk", "mount", "umount", "e2fsck", "resize2fs", "chroot", "xz", "dpkg-deb", "patch", "sync", "blockdev", "fsck.fat"):
            if not shutil.which(tool):
                raise RuntimeError(f"Bauwerkzeug fehlt: {tool}")
        image = image.resolve(strict=True)
        if not image.is_file():
            raise RuntimeError("Ein reguläres Kali-Image auswählen, kein Laufwerk.")
        include_remote = include_remote if download_only else configuration.remote is not None
        selected = optional_components.load_selected(components if download_only else configuration.components, self.check_cancel)
        required = package_bundle.required_packages(include_remote, components=selected)
        bundle = package_bundle.read_bundle(packages, BASE["sha256"], self.check_cancel,
                                            include_remote=include_remote, components=selected) if packages else None
        output_dir = output_dir.resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        result = output_dir / "pi4-wlan.img.xz"
        if result.exists() or (output_dir / "manifest.json").exists() or (output_dir / "packages").exists():
            raise RuntimeError("Ausgabe existiert bereits. Einen neuen Ausgabeordner verwenden.")
        self.progress(2, "Kali-Basis prüfen")
        base_hash = self.hash_file(image, 9, "Kali-Prüfsumme berechnet")
        if base_hash != BASE["sha256"]:
            raise RuntimeError("Die Prüfsumme passt nicht zur freigegebenen Kali-ARM64-Basis 2026.2.")
        self.progress(10, "Kali-Basis geprüft")
        work_base = Path("/var/tmp/kali-pi4-builder")
        work_base.mkdir(mode=0o700, exist_ok=True)
        if work_base.is_symlink() or work_base.stat().st_uid != 0:
            raise RuntimeError("Unsicheres Arbeitsverzeichnis.")
        work_base.chmod(0o700)
        with self.workspace(work_base) as work:
            work = Path(work)
            disk = work / "working.img"
            self.root = work / "root"
            self.root.mkdir()
            with (output_dir / "build.log").open("w", encoding="utf-8") as log:
                self.log = log
                self.progress(12, "Imagekopie entpacken")
                with image.open("rb") as compressed, lzma.LZMAFile(compressed) as source, disk.open("wb") as target:
                    last = 12
                    while block := source.read(4 * 1024 * 1024):
                        self.check_cancel()
                        target.write(block)
                        percent = min(34, 12 + int(22 * compressed.tell() / image.stat().st_size))
                        if percent > last:
                            last = percent
                            self.progress(percent, "Imagekopie entpacken")
                layout = json.loads(self.run(["sfdisk", "--json", str(disk)]))["partitiontable"]
                parts = layout["partitions"]
                if layout["label"] != "dos" or len(parts) != 2 or parts[1]["type"] != "83":
                    raise RuntimeError("Unerwartetes Kali-Partitionslayout; keine Änderung durchgeführt.")
                sector = layout.get("sectorsize", 512)
                with disk.open("r+b") as handle:
                    handle.truncate(disk.stat().st_size + 2 * 1024**3)
                size = disk.stat().st_size // sector - parts[1]["start"]
                self.run(["sfdisk", "--no-reread", "-N", "2", str(disk)],
                         input_text=f"start={parts[1]['start']}, size={size}, type=83\n")
                loop, mounts, boot_snapshot = None, [], None
                installed_help = None
                primary_error = None
                try:
                    # Finish attachment before honouring cancellation so cleanup knows
                    # the exact resource even if cancellation arrives during the syscall.
                    loop = self.run(["losetup", "--find", "--show", "--partscan", str(disk)],
                                    cancellable=False).strip()
                    self.loop = loop
                    for _ in range(50):
                        if Path(loop + "p2").exists():
                            break
                        self.check_cancel()
                        time.sleep(.1)
                    self.run(["e2fsck", "-pf", loop + "p2"], accepted=(0, 1))
                    self.run(["resize2fs", loop + "p2"])
                    self.run(["mount", loop + "p2", str(self.root)], cancellable=False)
                    mounts.append(self.root)
                    self.check_cancel()
                    os_release = (self.root / "etc/os-release").read_text()
                    if "ID=kali" not in os_release and 'ID="kali"' not in os_release:
                        raise RuntimeError("Die gemountete Kopie ist kein Kali-System.")
                    if self.chroot("dpkg", "--print-architecture").strip() != "arm64":
                        raise RuntimeError("Das Image verwendet nicht ARM64.")
                    fstab = (self.root / "etc/fstab").read_text()
                    boot = "boot/firmware" if "/boot/firmware" in fstab else "boot"
                    self.boot = self.root / boot
                    for source, destination, flags in (
                        (loop + "p1", self.root / boot, []),
                        ("/dev", self.root / "dev", ["--bind"]),
                        ("proc", self.root / "proc", ["-t", "proc"]),
                        ("/sys", self.root / "sys", ["--bind", "-o", "ro"]),
                    ):
                        destination.mkdir(parents=True, exist_ok=True)
                        self.run(["mount", *flags, source, str(destination)], cancellable=False)
                        mounts.append(destination)
                        self.check_cancel()
                    self.progress(40, "Kali-Pakete für WLAN, Desktop und Shell vorbereiten" if include_remote
                                  else "Kali-Pakete für das Steuernetz vorbereiten")
                    resolver = self.root / "etc/resolv.conf"
                    resolver_link = os.readlink(resolver) if resolver.is_symlink() else None
                    resolver_data = resolver.read_bytes() if resolver.is_file() and not resolver_link else None
                    self.write("etc/resolv.conf", Path("/etc/resolv.conf").read_text())
                    policy = self.root / "usr/sbin/policy-rc.d"
                    if policy.exists():
                        raise RuntimeError("Unerwartete vorhandene policy-rc.d; Basis prüfen.")
                    self.write("usr/sbin/policy-rc.d", "#!/bin/sh\nexit 101\n", 0o755)
                    if download_only:
                        package_bundle.download(self, staging, base_hash, include_remote=include_remote, components=selected)
                    elif bundle:
                        self.progress(50, "Lokale Pakete für WLAN, Desktop und Shell installieren" if include_remote
                                      else "Lokale WLAN- und DHCP-Pakete installieren")
                        package_bundle.install(self, Path(packages), bundle)
                    else:
                        with tor_provider.online(self, selected):
                            update_options = ("--error-on=any",) if tor_provider.selected(selected) else ()
                            self.chroot("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "update", *update_options)
                            self.progress(50, "Pakete für WLAN, Desktop und Shell installieren" if include_remote
                                          else "WLAN- und DHCP-Pakete installieren")
                            self.chroot("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y",
                                        "--no-install-recommends", *tor_provider.requests(required, selected))
                            tor_provider.verify_installed(self, enabled=tor_provider.selected(selected))
                    artifact_folder = None
                    if not download_only:
                        if packages:
                            artifact_folder = Path(packages) / "artifacts"
                        else:
                            artifact_folder = work / "artifacts"
                            self.progress(60, "Desktop- und WLAN-Dateien herunterladen" if include_remote else "WLAN-Treiber herunterladen")
                            package_bundle.download_artifacts(self, artifact_folder, include_remote=include_remote)
                        self.progress(62, "WLAN-Treiber installieren")
                        wifi_driver.install(self, artifact_folder / wifi_driver.SOURCE_ARTIFACT["file"])
                    policy.unlink()
                    resolver.unlink()
                    if resolver_link:
                        resolver.symlink_to(resolver_link)
                    elif resolver_data is not None:
                        resolver.write_bytes(resolver_data)
                    if not download_only:
                        self.progress(65, "Steuergeräte und WLAN konfigurieren")
                        prepare_base(self.root)
                        for path, (mode, content) in render(configuration).items():
                            self.write(path, content, mode)
                        keyboard.install(self, configuration.keyboard_layout)
                        hostname.install(self, configuration.hostname)
                        # The separate pi4-shell service owns SSH when remote access is installed.
                        prepare_ssh_alias(self.root)
                        self.chroot("systemctl", "mask", "ssh.service", "sshd.service", "ssh.socket")
                        if include_remote:
                            prepare_unused_sslh_generator(self.root)
                        self.chroot("systemctl", "unmask", "hostapd.service")
                        self.chroot("systemctl", "enable", "systemd-networkd", "hostapd", "dnsmasq", "nftables", "pi4-radio")
                        # Enabling networkd also enables wait-online. Our control AP is
                        # deliberately optional for global online readiness; boot must
                        # not wait for an eligible external network or a WLAN client.
                        self.chroot("systemctl", "disable", "systemd-networkd-wait-online.service")
                        self.chroot("dnsmasq", "--test")
                        self.chroot("dnsmasq", "--test", "--conf-file=/etc/dnsmasq.d/pi4-control.conf")
                        self.chroot("systemd-analyze", "verify", "hostapd.service", "dnsmasq.service", "pi4-radio.service")
                        if include_remote:
                            from . import certificates, web_access
                            self.progress(68, "Desktop und Shell einrichten")
                            remote.install(self, configuration.remote, artifact_folder,
                                           REPO / "deployment/guacamole-ui/resources")
                            self.progress(72, "HTTPS-Zugang einrichten")
                            certs = certificates.prepare(self, REPO / "private", output_dir)
                            web_access.install(self, certs)
                        if selected:
                            self.progress(73, "Ausgewählte Komponenten und Desktop-Hilfe installieren")
                            installed_help = optional_components.install(self, selected)
                        fan.install(self, configuration.fan)
                        boot_snapshot = {name: (self.boot / name).read_bytes()
                                         for name in ("config.txt", "cmdline.txt")}
                        installed_packages = self.chroot("dpkg-query", "-W", "-f=${Package}=${Version}\n",
                                                         *required, "systemd", wifi_driver.PACKAGE)
                        self.progress(75, "Imagekonfiguration geprüft")
                    self.chroot("apt-get", "clean")
                    self.run(["sync", "-f", str(self.root)])
                    self.run(["sync", "-f", str(self.boot)])
                except BaseException as error:
                    primary_error = error
                    raise
                finally:
                    # Cleanup must finish even when cancellation was requested.
                    try:
                        for mounted in reversed(mounts):
                            self.run(["umount", str(mounted)], cancellable=False)
                        if loop:
                            self.run(["blockdev", "--flushbufs", loop], cancellable=False)
                            self.run(["losetup", "--detach", loop], cancellable=False)
                            self.loop = None
                    except Exception as error:
                        self.cleanup_error = error
                        # Keep the first failure (including cancellation). A failed
                        # unmount also leaves self.loop set, preserving the workspace.
                        if primary_error is None:
                            raise
                self.check_cancel()
                if download_only:
                    self.progress(95, "Paketordner fertigstellen")
                else:
                    self.normalize_boot_state(disk, work, parts[0], sector)
                    self.verify_boot_files(disk, boot_snapshot, work)
                    self.finish_image(disk, output_dir, result, configuration, installed_packages, selected,
                                      desktop_help=installed_help)
        if download_only:
            self.check_cancel()
            result = output_dir / "packages"
            staging.rename(result)
        self.progress(100, "Pakete heruntergeladen" if download_only else "Image erstellt")
        return str(result)

    def finish_image(self, disk, output_dir, result, configuration, installed_packages, components=(),
                     *, desktop_help=None):
        self.progress(78, "Fertiges Image komprimieren")
        partial = output_dir / "pi4-wlan.img.xz.partial"
        try:
            self.compress(disk, partial)
            output_hash = self.hash_file(partial, 98, "Ausgabe prüfen")
            manifest = {"base": BASE, "output_sha256": output_hash, "architecture": "arm64",
                        "milestone": "guacamole" if configuration.remote else "control-wifi-only", "devices": len(configuration.devices),
                        "keyboard_layout": configuration.keyboard_layout,
                        "hostname": configuration.hostname,
                        "packages": installed_packages.strip().splitlines()}
            if configuration.remote:
                manifest["remote"] = {"guacamole": remote.LOCK["guacamole"], "tomcat": remote.LOCK["tomcat"],
                                      "username": "kali", "direct_ssh": configuration.remote.direct_ssh}
            if components:
                manifest["components"] = optional_components.locks(components)
            if desktop_help is not None:
                manifest["desktop_help"] = desktop_help
            if tor_provider.selected(components):
                manifest["tor_provider"] = tor_provider.identity()
            if configuration.fan is not None:
                manifest["fan"] = fan.summary(configuration.fan)
            (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
            (output_dir / "pi4-wlan.img.xz.sha256").write_text(output_hash + "  pi4-wlan.img.xz\n")
            partial.rename(result)
        finally:
            partial.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--cancel-file", required=True)
    parser.add_argument("--packages")
    parser.add_argument("--download-packages", action="store_true")
    parser.add_argument("--with-remote", action="store_true", help="Include desktop/shell dependencies in a package download")
    args = parser.parse_args()
    build = Build(args.cancel_file)
    try:
        if args.download_packages:
            raw = "" if sys.stdin.isatty() else sys.stdin.read()
            payload = json.loads(raw) if raw.strip() else {}
            if not isinstance(payload, dict) or set(payload) - {"components"}:
                raise ValueError("Paketdownload erwartet ausschließlich eine Komponentenauswahl.")
            config = None
            selected = optional_components.validate_selections(payload.get("components", []))
        else:
            config = validate(json.load(sys.stdin))
            selected = ()
        result = build.execute(Path(args.image), Path(args.output), config,
                               packages=Path(args.packages) if args.packages else None,
                               download_only=args.download_packages, include_remote=args.with_remote, components=selected)
        print(json.dumps({"status": "complete", "output": result}), flush=True)
    except Cancelled as error:
        print(json.dumps({"status": "cancelled", "message": build.error_message(error)}), flush=True)
        return 2
    except Exception as error:
        print(json.dumps({"status": "failed", "message": build.error_message(error)}, ensure_ascii=False), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
