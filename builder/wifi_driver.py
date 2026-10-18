"""Apply the upstream standalone-AP fix to the pinned Kali DKMS source package.

Downloads and caching belong to packages.py. All installation happens inside the
disposable image copy; no host or Pi service is started or module reloaded.
"""
import gzip
import hashlib
from pathlib import Path
import shutil
import tempfile

SOURCE_VERSION = "6.12.2"
VERSION = "6.12.2+pi4.1"
PACKAGE = "brcmfmac-nexmon-dkms"
MODULE = "brcmfmac-nexmon"
KERNEL = "6.12.34+rpt-rpi-v8"
SRCVERSION = "DBB48661062BB9255FCE54E"
VERMAGIC = f"{KERNEL} SMP preempt mod_unload modversions aarch64"
SOURCE_SHA256 = "e84b68fe35f8c065e0e9513f5a0f542236204c0c9ab6db7a32540988b22262ae"
SOURCE_ARTIFACT = {
    "file": f"{PACKAGE}_{SOURCE_VERSION}_all.deb",
    "url": f"https://kali.download/kali/pool/contrib/b/{PACKAGE}/{PACKAGE}_{SOURCE_VERSION}_all.deb",
    "algorithm": "sha256", "digest": SOURCE_SHA256, "sha256": SOURCE_SHA256,
}
SOURCE = Path(__file__).resolve().parent.parent / "deployment/wifi"
PATCH = SOURCE / "3776c685-kali-6.12.2.patch"
HASHES = {
    "cfg80211.c": ("381bdb0aeeac1e2907eee54be53c16eb89c81e15aff0a72f6f02fb895e17037e",
                   "b860253fbe885f3525a7cfd18c4b775ea2bcc75bf1139ba91fdb85bfea630a17"),
    "p2p.c": ("b8f06b3b9314bf78df0dc28b7dc7713904f86f512b4ca6abd73d51396dbd8131",
              "628229aa33db28fb92ec8c98fd07c8c83a35ea41318410b12c590d22b986f331"),
    "p2p.h": ("53ddd5be1c28b118d0faa2dc1204a96c8dfcca1b2d587900bd5a4e24f6d92ba8",
              "22ef3d1394b01eb096c67fcd08396f2b233ac840af1632d52716580088a6567f"),
}


def verify_source(path, check_cancel=lambda: None):
    path = Path(path)
    check_cancel()
    if path.is_symlink() or not path.is_file():
        raise ValueError("Offizielles WLAN-Treiberpaket fehlt.")
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("WLAN-Treiberpaket stimmt nicht mit der geprüften Kali-Version überein.")


def _replace(path, before, after):
    content = path.read_text(encoding="utf-8")
    if content.count(before) != 1:
        raise RuntimeError(f"Unerwartete WLAN-Paketvorlage: {path.name}")
    path.write_text(content.replace(before, after), encoding="utf-8")


def _check_sources(directory, index):
    for name, hashes in HASHES.items():
        if hashlib.sha256((directory / name).read_bytes()).hexdigest() != hashes[index]:
            raise RuntimeError(f"Unbekannter WLAN-Treiberquelltext: {name}")


def repack(build, source_deb, output_dir):
    """Create a local version from the verified official DEB using standard dpkg."""
    source_deb = Path(source_deb)
    verify_source(source_deb, build.check_cancel)
    source_deb = source_deb.resolve()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"{PACKAGE}_{VERSION}_all.deb"
    if destination.exists():
        raise RuntimeError("Lokales WLAN-Treiberpaket existiert bereits.")
    with tempfile.TemporaryDirectory(prefix="wifi-package-", dir=output_dir) as temporary:
        stage = Path(temporary) / "package"
        build.run(["dpkg-deb", "--raw-extract", str(source_deb), str(stage)])
        old_source = stage / f"usr/src/{MODULE}-{SOURCE_VERSION}"
        new_source = stage / f"usr/src/{MODULE}-{VERSION}"
        _check_sources(old_source, 0)
        old_source.rename(new_source)
        build.run(["patch", "--batch", "--fuzz=0", "-p1", "--directory", str(new_source),
                   "--input", str(PATCH)])
        _check_sources(new_source, 1)
        control = stage / "DEBIAN/control"
        _replace(control, f"Version: {SOURCE_VERSION}\n", f"Version: {VERSION}\n")
        _replace(control, "Maintainer: Kali Developers <devel@kali.org>\n",
                 "Maintainer: Pi4 Builder <builder@localhost>\n"
                 "Original-Maintainer: Kali Developers <devel@kali.org>\n")
        for name in ("postinst", "prerm"):
            _replace(stage / "DEBIAN" / name, f"DKMS_VERSION={SOURCE_VERSION}\n",
                     f"DKMS_VERSION={VERSION}\n")
        _replace(new_source / "dkms.conf", f'PACKAGE_VERSION="{SOURCE_VERSION}"\n',
                 f'PACKAGE_VERSION="{VERSION}"\n')
        changelog = stage / f"usr/share/doc/{PACKAGE}/changelog.gz"
        entry = (f"{PACKAGE} ({VERSION}) kali-dev; urgency=medium\n\n"
                 "  * Apply upstream 3776c685ebe5f43e9060af06872661de55e80b9a\n"
                 "    to fix action-frame transmission in standalone AP mode.\n\n"
                 " -- Pi4 Builder <builder@localhost>  Sun, 18 Oct 2026 00:00:00 +0000\n\n")
        changelog.write_bytes(gzip.compress(entry.encode() + gzip.decompress(changelog.read_bytes()), mtime=0))
        files = sorted(p for p in stage.rglob("*") if p.is_file() and "DEBIAN" not in p.relative_to(stage).parts)
        (stage / "DEBIAN/md5sums").write_text("".join(
            f"{hashlib.md5(p.read_bytes()).hexdigest()}  {p.relative_to(stage).as_posix()}\n" for p in files))
        size = sum((p.stat().st_size + 1023) // 1024 for p in files)
        _replace(control, "Installed-Size: 1080\n", f"Installed-Size: {size}\n")
        build.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(stage), str(destination)])
    return destination


def install(build, source_deb):
    """Install only in the image copy and verify the explicit Pi 4 boot kernel."""
    with tempfile.TemporaryDirectory(prefix="wifi-driver-", dir=build.root.parent) as temporary:
        package = repack(build, source_deb, Path(temporary))
        image_tmp = build.root / "var/tmp"
        image_tmp.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pi4-wifi-", dir=image_tmp) as target:
            target = Path(target)
            shutil.copyfile(package, target / package.name)
            relative = "/" + (target / package.name).relative_to(build.root).as_posix()
            build.chroot("env", "DEBIAN_FRONTEND=noninteractive", "dpkg", "-i", relative)
        version = build.chroot("dpkg-query", "-W", "-f=${Version}", PACKAGE).strip()
        if version != VERSION:
            raise RuntimeError("Korrigierte WLAN-Treiberversion wurde nicht installiert.")
        status = build.chroot("dkms", "status", "-m", MODULE, "-v", VERSION, "-k", KERNEL)
        installed = f"{MODULE}/{VERSION}, {KERNEL}, aarch64: installed"
        if not any(line == installed or line.startswith(installed + " (") for line in status.splitlines()):
            raise RuntimeError("WLAN-Treiber wurde nicht für den Pi-4-Kernel installiert.")
        for field, expected in (("srcversion", SRCVERSION), ("vermagic", VERMAGIC)):
            value = build.chroot("modinfo", "-k", KERNEL, "-F", field, "brcmfmac").strip()
            if value != expected:
                raise RuntimeError(f"Installierter WLAN-Treiber besteht die Prüfung nicht: {field}")
        build.write("usr/share/doc/pi4-wifi-driver/3776c685.patch", PATCH.read_text(encoding="utf-8"))
        build.write("usr/share/doc/pi4-wifi-driver/README.md", (SOURCE / "README.md").read_text(encoding="utf-8"))
