"""Fixed, optional Tor Project provider; no user-supplied repositories or hooks."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat


SOURCE = Path(__file__).resolve().parent.parent / "deployment/tor"
VERSION = "0.4.9.14-1~d13.trixie+1"
FINGERPRINT = "A3C4F0F979CAA22CDBA8F512EE8CBC9E886DDD89"
KEY_SHA256 = "f2d60f042bae9da3f4857a0a7ce36ea7c945e2cc725c283ae579eb526c844f05"
EXPECTED = {
    "format": 1,
    "id": "tor-project-trixie-arm64",
    "repository": "https://deb.torproject.org/torproject.org",
    "suite": "trixie",
    "component": "main",
    "architecture": "arm64",
    "tor_version": VERSION,
    "signing_fingerprint": FINGERPRINT,
    "key_file": "tor-archive-keyring.gpg",
    "key_sha256": KEY_SHA256,
}
KEY_PATH = "usr/share/keyrings/pi4-tor-provider.gpg"
SOURCE_PATH = "etc/apt/sources.list.d/pi4-tor-provider.sources"
PREFERENCES_PATH = "etc/apt/preferences.d/pi4-tor-provider"


def selected(components):
    return any(item.selection.id == "tor-control" for item in components)


def selected_in_cache(data):
    return any(item.get("id") == "tor-control" for item in data.get("components", []))


def identity():
    """Portable preflight: no GnuPG, WSL, APT or network call on Windows."""
    lock = SOURCE / "provider.lock.json"
    key = SOURCE / EXPECTED["key_file"]
    if lock.is_symlink() or key.is_symlink() or not lock.is_file() or not key.is_file():
        raise ValueError("The fixed Tor provider files are missing or unsafe.")
    raw = lock.read_bytes()
    if json.loads(raw) != EXPECTED or hashlib.sha256(key.read_bytes()).hexdigest() != KEY_SHA256:
        raise ValueError("The fixed Tor provider lock or public key has changed.")
    return {**EXPECTED, "lock_sha256": hashlib.sha256(raw).hexdigest()}


def requests(packages, components):
    """Pin only Tor; other packages retain the ordinary Kali resolver path."""
    if not selected(components):
        return packages
    return tuple("tor=" + VERSION if name == "tor" else name for name in packages)


def validate_cache(data, *, enabled):
    if not enabled:
        if "tor_provider" in data:
            raise ValueError("A Tor provider cache requires the selected Tor component.")
        return
    if data.get("versions", {}).get("tor") != VERSION:
        raise ValueError("Tor package cache requires " + VERSION + "; download a new package bundle.")
    if data.get("tor_provider") != identity():
        raise ValueError("Tor package cache does not match the reviewed provider/key; download a new package bundle.")


def prevent_downgrade(build):
    # This only runs in the isolated ARM64 working copy. A newer installed Tor
    # is rejected explicitly rather than asking APT to downgrade it to our pin.
    output = build.chroot("dpkg-query", "-W", "-f=${db:Status-Status}\t${Version}\n", "tor", accepted=(0, 1))
    installed = [line.split("\t", 1)[1] for line in output.splitlines() if line.startswith("installed\t")]
    if len(installed) > 1:
        raise ValueError("Cannot determine the installed Tor version.")
    if installed:
        try:
            build.chroot("dpkg", "--compare-versions", installed[0], "le", VERSION)
        except RuntimeError as error:
            raise ValueError("Refusing to downgrade installed Tor " + installed[0] + " to " + VERSION + ".") from error


def verify_installed(build, *, enabled):
    if enabled:
        actual = build.chroot("dpkg-query", "-W", "-f=${Version}", "tor").strip()
        if actual != VERSION:
            raise ValueError("Installed Tor does not match the reviewed provider version: " + VERSION + ".")


@contextmanager
def online(build, components):
    """Temporarily add only the reviewed source to the mounted working copy."""
    if not selected(components):
        yield None
        return
    receipt = identity()
    root = Path(build.root).resolve()
    if root == root.parent or not root.is_dir():
        raise ValueError("Tor provider requires a mounted working copy.")
    source = ("Types: deb\nURIs: " + EXPECTED["repository"] + "\nSuites: trixie\nComponents: main\n"
              "Architectures: arm64\nSigned-By: /" + KEY_PATH + " " + FINGERPRINT + "\n")
    # The package regex expands to specific pins. Unlike a generic Package: *
    # priority, another broad release preference cannot override the exclusion.
    # Tor's explicit allowance must be the first matching specific record.
    preferences = ("Package: tor\nPin: origin deb.torproject.org\nPin-Priority: 991\n\n"
                   "Package: /.+/\nPin: origin deb.torproject.org\nPin-Priority: -1\n")
    files = ((KEY_PATH, (SOURCE / EXPECTED["key_file"]).read_bytes()),
             (SOURCE_PATH, source.encode("ascii")), (PREFERENCES_PATH, preferences.encode("ascii")))
    if hashlib.sha256(files[0][1]).hexdigest() != KEY_SHA256:
        raise ValueError("Tor provider public key changed during preparation.")
    for relative, _data in files:
        target = root / relative
        if target.exists() or target.is_symlink():
            raise ValueError("Refusing to overwrite an existing Tor provider file: " + relative)
        if not target.parent.resolve().is_relative_to(root):
            raise ValueError("Tor provider path leaves the working copy.")
    created, primary = [], None
    try:
        for relative, data in files:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                info = os.fstat(stream.fileno())
                created.append((target, info.st_dev, info.st_ino))
                stream.write(data)
            target.chmod(0o644)
        prevent_downgrade(build)
        yield receipt
    except BaseException as error:
        primary = error
        raise
    finally:
        failures = []
        for target, device, inode in reversed(created):
            try:
                info = target.lstat()
                if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != (device, inode):
                    raise ValueError("Managed Tor provider file was replaced: " + str(target.relative_to(root)))
                target.unlink()
            except (OSError, ValueError) as error:
                failures.append(str(error))
        if failures:
            cleanup = RuntimeError("Temporary Tor provider cleanup failed: " + "; ".join(failures))
            if primary is None:
                raise cleanup
            build.cleanup_error = cleanup
