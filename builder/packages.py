"""Reusable, base-specific package bundles. APT resolves dependencies, not the builder."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import urllib.request

from . import remote, wifi_driver

REQUIRED = ("hostapd", "dnsmasq", "nftables", "rfkill")


def required_packages(include_remote=False):
    return tuple(dict.fromkeys((*REQUIRED, *remote.REQUIRED, "nginx"))) if include_remote else REQUIRED


def artifacts(include_remote=False):
    return (wifi_driver.SOURCE_ARTIFACT, *remote.ARTIFACTS) if include_remote else (wifi_driver.SOURCE_ARTIFACT,)


def verify_artifacts(folder, check_cancel=lambda: None, *, include_remote=False):
    wifi_driver.verify_source(Path(folder) / wifi_driver.SOURCE_ARTIFACT["file"], check_cancel)
    if include_remote:
        remote.verify_artifacts(folder, check_cancel)


def download_artifacts(build, destination, *, include_remote=False):
    destination.mkdir(parents=True, exist_ok=True)
    for artifact in artifacts(include_remote):
        build.check_cancel()
        target = destination / artifact["file"]
        with urllib.request.urlopen(artifact["url"], timeout=30) as response, target.open("wb") as stream:
            while block := response.read(1024 * 1024):
                build.check_cancel()
                stream.write(block)
    verify_artifacts(destination, build.check_cancel, include_remote=include_remote)


def digest(path, check_cancel=lambda: None):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(4 * 1024 * 1024):
            check_cancel()
            result.update(block)
    return result.hexdigest()


def read_bundle(folder, base_hash, check_cancel=lambda: None, *, include_remote=False):
    """Reject incomplete bundles before a working image is created."""
    folder = Path(folder).resolve()
    try:
        data = json.loads((folder / "packages.json").read_text(encoding="utf-8"))
        if data["format"] != 1 or data["architecture"] != "arm64":
            raise ValueError("Unbekanntes Paketformat oder falsche Architektur.")
        if data["base_sha256"] != base_hash:
            raise ValueError("Paketordner gehört zu einem anderen Kali-Image.")
        required = required_packages(include_remote)
        if data["required"] != list(required):
            raise ValueError("Paketordner passt nicht zu den benötigten Paketen dieses Builders.")
        versions = data["versions"]
        if not isinstance(versions, dict) or not set(required) <= versions.keys():
            raise ValueError("Paketversionen fehlen.")
        for name, version in versions.items():
            if (not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", name)
                    or not isinstance(version, str) or not re.fullmatch(r"[0-9][A-Za-z0-9.+:~_-]*", version)):
                raise ValueError("Ungültige Paketversion.")
        names, packages = set(), set()
        for entry in data["files"]:
            check_cancel()
            name = entry["file"]
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+%:~=-]*\.deb", name) or name in names:
                raise ValueError("Ungültiger oder doppelter Paketdateiname.")
            names.add(name)
            if entry["package"] in packages or versions.get(entry["package"]) != entry["version"]:
                raise ValueError("Widersprüchliche Paketversionen.")
            packages.add(entry["package"])
            if entry["architecture"] not in ("arm64", "all"):
                raise ValueError(f"Falsche Paketarchitektur: {name}")
            path = folder / name
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Paketdatei fehlt: {name}")
            if path.stat().st_size != entry["size"] or digest(path, check_cancel) != entry["sha256"]:
                raise ValueError(f"Paketdatei beschädigt: {name}")
        if {path.name for path in folder.glob("*.deb")} != names:
            raise ValueError("Paketordner enthält Dateien, die nicht zur Prüfliste gehören.")
        if not versions.keys() <= packages | set(required):
            raise ValueError("Paketdateien fehlen in der Prüfliste.")
        pins = [{key: item[key] for key in ("file", "algorithm", "digest")}
                for item in artifacts(include_remote)]
        if data.get("artifacts", []) != pins:
            raise ValueError("Paketordner passt nicht zum aktuellen WLAN-/Desktop-Stand. Pakete erneut herunterladen.")
        verify_artifacts(folder / "artifacts", check_cancel, include_remote=include_remote)
        return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"Paketordner ungültig: {error}") from error


def download(build, destination, base_hash, *, include_remote=False):
    """Run against the unchanged base's package database and export all APT downloads."""
    build.chroot("apt-get", "clean")
    build.chroot("apt-get", "update", "--error-on=any")
    build.progress(50, "Pakete und Abhängigkeiten herunterladen")
    build.chroot("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y",
                 "--no-install-recommends", "--download-only", *required_packages(include_remote))
    destination.mkdir(exist_ok=True)
    files, versions = [], {}
    for path in sorted((build.root / "var/cache/apt/archives").glob("*.deb")):
        build.check_cancel()
        package, version, architecture = build.chroot(
            "dpkg-deb", "--show", "--showformat=${Package}\t${Version}\t${Architecture}\n",
            "/var/cache/apt/archives/" + path.name).strip().split("\t")
        target = destination / path.name
        shutil.copyfile(path, target)
        versions[package] = version
        files.append({"file": path.name, "package": package, "version": version,
                      "architecture": architecture, "size": target.stat().st_size,
                      "sha256": digest(target, build.check_cancel)})
    # A requested package can already be current in the pinned base.
    for package in required_packages(include_remote):
        if package not in versions:
            versions[package] = build.chroot("dpkg-query", "-W", "-f=${Version}", package).strip()
    data = {"format": 1, "base_sha256": base_hash, "architecture": "arm64",
            "required": list(required_packages(include_remote)), "versions": versions, "files": files}
    build.progress(60, "Desktop- und WLAN-Dateien herunterladen" if include_remote else "WLAN-Treiber herunterladen")
    download_artifacts(build, destination / "artifacts", include_remote=include_remote)
    data["artifacts"] = [{key: item[key] for key in ("file", "algorithm", "digest")}
                         for item in artifacts(include_remote)]
    (destination / "packages.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    read_bundle(destination, base_hash, build.check_cancel, include_remote=include_remote)
    build.progress(75, "Paketdateien und Prüfsummen geprüft")


def install(build, folder, data):
    """Install only local archives; no index refresh, no fallback download."""
    staging = build.root / "var/tmp/pi4-builder-packages"
    staging.mkdir()
    try:
        (staging / "partial").mkdir()
        manual = set(build.chroot("apt-mark", "showmanual").splitlines())
        for entry in data["files"]:
            build.check_cancel()
            target = staging / entry["file"]
            shutil.copyfile(folder / entry["file"], target)
            if digest(target, build.check_cancel) != entry["sha256"]:
                raise ValueError(f"Paketdatei beim Kopieren verändert: {entry['file']}")
        local_files = ["/var/tmp/pi4-builder-packages/" + entry["file"] for entry in data["files"]]
        requested = [name + "=" + data["versions"][name] for name in data["required"]
                     if name not in {entry["package"] for entry in data["files"]}]
        # With --no-download APT must find the local files in its archive cache.
        build.chroot("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y",
                     "--no-download", "--no-install-recommends",
                     "-o", "Dir::Cache::archives=/var/tmp/pi4-builder-packages",
                     *local_files, *requested)
        installed = build.chroot("dpkg-query", "-W", "-f=${Package}\t${Version}\n", *data["versions"])
        actual = dict(line.split("\t") for line in installed.strip().splitlines())
        if actual != data["versions"]:
            raise RuntimeError("Installierte Paketversionen stimmen nicht mit dem Paketordner überein.")
        automatic = sorted(set(data["versions"]) - manual - set(data["required"]))
        if automatic:
            build.chroot("apt-mark", "auto", *automatic)
        build.chroot("apt-mark", "manual", *data["required"])
        build.chroot("apt-get", "check")
    finally:
        shutil.rmtree(staging)
