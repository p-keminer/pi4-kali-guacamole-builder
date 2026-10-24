"""Read locked local component archives as data; never execute installation hooks."""
from dataclasses import dataclass
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import tarfile

from . import cheatsheets

ID = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
SHA = r"[0-9a-f]{64}"
MAX_ARCHIVE = 16 * 1024 * 1024
MAX_UNPACKED = 32 * 1024 * 1024
MAX_FILE = 8 * 1024 * 1024
MAX_SELECTED = 64 * 1024 * 1024
HELP = "usr/local/share/automations/help/docs"
AUTO_LAUNCHER = "usr/bin/auto"
AUTO_LAUNCHER_SOURCE = "components/auto-cli/files/auto-launcher.sh"
AUTO_LAUNCHER_CONTENT = b'#!/bin/sh\nexec /usr/local/bin/auto "$@"\n'
# Local experiments are not selectable, including previously built archives.
LOCAL_ONLY_COMPONENTS = frozenset({"proxy-control"})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Doppeltes JSON-Feld im Komponentenpaket.")
        result[key] = value
    return result


def decode_json(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)


def relative_path(value):
    require(isinstance(value, str) and len(value) <= 240 and re.fullmatch(r"[A-Za-z0-9_.+/-]+", value), "Ungültiger Komponentenpfad.")
    require(not value.startswith("/") and all(part not in ("", ".", "..") for part in value.split("/")), "Komponentenpfad muss relativ und normalisiert sein.")
    return value


def string_list(value, pattern, nonempty=True):
    require(isinstance(value, list) and (value or not nonempty) and
            all(isinstance(item, str) and re.fullmatch(pattern, item) for item in value), "Ungültige Komponentenliste.")
    require(len(value) == len(set(value)), "Doppelter Komponenteneintrag.")


def conflicts(paths, value):
    return any(value == path or value.startswith(path + "/") or path.startswith(value + "/") for path in paths)


@dataclass(frozen=True)
class Selection:
    id: str
    version: str
    sha256: str
    archive: str

    def lock(self):
        return {"id": self.id, "version": self.version, "sha256": self.sha256}


@dataclass(frozen=True)
class Component:
    selection: Selection
    manifest: dict
    files: dict

    def summary(self):
        return {**self.selection.lock(), "archive": self.selection.archive,
                "name": self.manifest["name"], "description": self.manifest["description"],
                "requires_auto": needs_cli(self), "requires": dependencies(self),
                **({"minimum_versions": self.manifest["minimum_versions"]}
                   if "minimum_versions" in self.manifest else {})}


def validate_selections(data):
    require(isinstance(data, list) and len(data) <= 32, "Komponenten müssen als Liste mit höchstens 32 Einträgen angegeben werden.")
    result, ids = [], set()
    for item in data:
        require(isinstance(item, dict) and set(item) == {"id", "version", "sha256", "archive"}, "Komponentenauswahl benötigt ID, Version, SHA-256 und Archivpfad.")
        for key, pattern in (("id", ID), ("version", VERSION), ("sha256", SHA)):
            require(isinstance(item[key], str) and re.fullmatch(pattern, item[key]), "Ungültige Komponentenkennung, Version oder Prüfsumme.")
        require(item["id"] not in LOCAL_ONLY_COMPONENTS, "Lokale Experimentalkomponente ist vom Imagebau ausgeschlossen: " + item["id"])
        require(isinstance(item["archive"], str) and item["archive"] and not any(ord(c) < 32 for c in item["archive"]), "Ungültiger Komponentenarchivpfad.")
        require(item["id"] not in ids, "Eine Komponente darf nur einmal ausgewählt werden.")
        ids.add(item["id"])
        result.append(Selection(**item))
    return tuple(sorted(result, key=lambda item: item.id))


def validate_manifest(data, *, require_docs=True):
    required = {"schema_version", "id", "version", "name", "description", "default_enabled", "targets", "packages", "files"}
    require(isinstance(data, dict) and required <= data.keys() and not data.keys() - required - {"hardware", "requires", "minimum_versions"}, "Ungültiges Komponentenmanifest.")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1 and data["default_enabled"] is False, "Unbekannte oder standardmäßig aktivierte Komponente.")
    require(isinstance(data["id"], str) and re.fullmatch(ID, data["id"]) and isinstance(data["version"], str) and re.fullmatch(VERSION, data["version"]), "Ungültige Komponentenkennung oder Version.")
    for key in ("name", "description"):
        require(isinstance(data[key], str) and 0 < len(data[key].strip()) <= 500 and not any(ord(c) < 32 for c in data[key]), "Ungültige Komponentenbeschreibung.")
    targets = data["targets"]
    require(isinstance(targets, dict) and set(targets) == {"distributions", "architectures"}, "Ungültiges Komponentenziel.")
    string_list(targets["distributions"], r"kali|debian")
    string_list(targets["architectures"], r"arm64|amd64|armhf")
    require("kali" in targets["distributions"] and "arm64" in targets["architectures"], "Komponente unterstützt Kali ARM64 nicht.")
    string_list(data["packages"], r"[a-z0-9][a-z0-9+.-]*", False)
    requested = data.get("requires", [])
    string_list(requested, ID, False)
    require(len(requested) <= 32 and data["id"] not in requested, "Invalid component dependencies.")
    minimum = data.get("minimum_versions", {})
    require(isinstance(minimum, dict) and len(minimum) <= 32 and all(
        isinstance(identifier, str) and re.fullmatch(ID, identifier) and identifier != data["id"]
        and isinstance(version, str) and re.fullmatch(VERSION, version)
        for identifier, version in minimum.items()), "Ungültige Komponenten-Versionsanforderung.")
    hardware = data.get("hardware", {})
    require(isinstance(hardware, dict) and not hardware.keys() - {"usb_ids", "kernel_modules"}, "Ungültige Komponentenhardware.")
    if "usb_ids" in hardware:
        string_list(hardware["usb_ids"], r"[0-9a-f]{4}:[0-9a-f]{4}")
    if "kernel_modules" in hardware:
        string_list(hardware["kernel_modules"], r"[A-Za-z0-9_]+")
    require(isinstance(data["files"], list) and 1 <= len(data["files"]) <= 256, "Ungültige Komponentendateien.")
    destinations = set()
    for item in data["files"]:
        require(isinstance(item, dict) and set(item) == {"source", "destination", "mode"}, "Ungültige Komponentendateizuordnung.")
        source, destination = relative_path(item["source"]), relative_path(item["destination"])
        require(source.startswith(("kali/python/", "kali/bash/", f"components/{data['id']}/files/")), "Ungültige Komponentenquelle.")
        launcher = (data["id"] == "auto-cli" and destination == AUTO_LAUNCHER
                    and source == AUTO_LAUNCHER_SOURCE and item["mode"] == "0755")
        require((destination.startswith(("usr/local/", "etc/")) or launcher)
                and item["mode"] in ("0644", "0755"), "Ungültiges Komponentenziel oder Dateirecht.")
        require(not conflicts(destinations, destination), "Kollidierende Komponentenzielpfade.")
        destinations.add(destination)
        if destination.startswith(HELP + "/"):
            require(any(destination == f"{HELP}/{lang}/{data['id']}.txt" and
                        source in (f"kali/python/docs/{lang}/{data['id']}.txt", f"kali/bash/docs/{lang}/{data['id']}.txt")
                        for lang in ("de", "en")) and item["mode"] == "0644", "Ungültige Komponentenhilfe.")
    if require_docs:
        require(all(f"{HELP}/{lang}/{data['id']}.txt" in destinations for lang in ("de", "en")), "Deutsche und englische Komponentenhilfe fehlen.")
    return data


def read_archive(selection, check_cancel=lambda: None, *, require_docs=True):
    path = Path(selection.archive)
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= MAX_ARCHIVE, "Komponentenarchiv fehlt, ist ein Symlink oder zu groß.")
    check_cancel()
    # Bound the read too: a local file may grow after the initial stat.
    with path.open("rb") as stream:
        data = stream.read(MAX_ARCHIVE + 1)
    require(len(data) <= MAX_ARCHIVE and hashlib.sha256(data).hexdigest() == selection.sha256, "Komponentenarchiv stimmt nicht mit der ausgewählten SHA-256 überein.")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
            raw = compressed.read(MAX_UNPACKED + 1)
        require(len(raw) <= MAX_UNPACKED, "Entpacktes Komponentenarchiv ist zu groß.")
        contents, modes = {}, {}
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            for member in archive:
                check_cancel()
                name = relative_path(member.name)
                require(member.isreg() and member.type in (tarfile.REGTYPE, tarfile.AREGTYPE) and not member.pax_headers,
                        "Komponentenarchiv darf nur reguläre Dateien enthalten.")
                require(name not in contents and len(contents) < 259 and 0 <= member.size <= MAX_FILE,
                        "Doppelte oder zu große Komponentendatei.")
                require(member.mode in (0o644, 0o755) and member.uid == member.gid == 0, "Ungültige Archivdateirechte.")
                contents[name] = archive.extractfile(member).read(MAX_FILE + 1)
                require(len(contents[name]) == member.size, "Unvollständige Komponentendatei.")
                modes[name] = f"{member.mode:04o}"
        require(all(name in contents for name in ("component.json", "contents.json", "README.md")), "Unvollständiges Komponentenarchiv.")
        require(len(contents["component.json"]) <= 131072 and len(contents["contents.json"]) <= 262144, "Komponentenmanifest ist zu groß.")
        manifest = validate_manifest(decode_json(contents["component.json"]), require_docs=require_docs)
        require((manifest["id"], manifest["version"]) == (selection.id, selection.version), "Komponenten-ID oder Version stimmt nicht mit der Auswahl überein.")
        expected = {"component.json", "README.md", "contents.json"} | {"payload/" + item["destination"] for item in manifest["files"]}
        require(set(contents) == expected, "Komponentenarchiv enthält fehlende oder nicht deklarierte Dateien.")
        index = decode_json(contents["contents.json"])
        require(isinstance(index, dict) and set(index) == expected - {"contents.json"}, "Ungültige Komponentenprüfliste.")
        for name, entry in index.items():
            require(isinstance(entry, dict) and set(entry) == {"sha256", "size", "mode"} and
                    type(entry["size"]) is int and entry["size"] == len(contents[name]) and
                    entry["sha256"] == hashlib.sha256(contents[name]).hexdigest() and entry["mode"] == modes[name],
                    "Komponentendatei stimmt nicht mit ihrer Prüfliste überein.")
        require(all(modes[name] == "0644" for name in ("component.json", "README.md", "contents.json")), "Ungültige Metadatenrechte.")
        files = {}
        for item in manifest["files"]:
            name = "payload/" + item["destination"]
            require(modes[name] == item["mode"], "Dateirechte widersprechen dem Komponentenmanifest.")
            files[item["destination"]] = (int(item["mode"], 8), contents[name])
            if item["destination"] == AUTO_LAUNCHER:
                require(contents[name] == AUTO_LAUNCHER_CONTENT, "Ungültiger auto-Startbefehl.")
            if item["destination"].startswith(HELP + "/"):
                text = contents[name].decode("utf-8")
                require(len(contents[name]) <= 65536 and bool(text.strip()) and "\0" not in text, "Komponentenhilfe muss kurzer UTF-8-Text sein.")
        return Component(selection, manifest, files)
    except (OSError, EOFError, tarfile.TarError, UnicodeError, KeyError, TypeError) as error:
        raise ValueError("Komponentenarchiv ist ungültig: " + str(error)) from error


def needs_cli(component):
    return any(path.startswith("usr/local/libexec/automations/") for path in component.files)


def dependencies(component):
    required = set(component.manifest.get("requires", []))
    if needs_cli(component) and component.selection.id != "auto-cli":
        required.add("auto-cli")
    return sorted(required)


def validate_dependencies(components, *, require_all=True, check_versions=True):
    available = {item.selection.id: item for item in components}
    visited, pending = set(), set()
    def visit(identifier):
        if identifier not in available:
            require(not require_all, "Missing required component: " + identifier)
            return
        require(identifier not in pending, "Component dependency cycle detected.")
        if identifier in visited:
            return
        pending.add(identifier)
        for dependency in dependencies(available[identifier]):
            visit(dependency)
        pending.remove(identifier)
        visited.add(identifier)
    for identifier in available:
        visit(identifier)
    if check_versions:
        for component in components:
            for identifier, minimum in component.manifest.get("minimum_versions", {}).items():
                if identifier not in available:
                    continue  # Optional compatibility constraint; requires controls presence.
                actual = available[identifier].selection.version
                require(tuple(map(int, actual.split("."))) >= tuple(map(int, minimum.split("."))),
                        "Komponentenversion nicht kompatibel: " + component.selection.id + " → "
                        + identifier + " >= " + minimum + " (" + actual + ")")


def load_selected(selections, check_cancel=lambda: None):
    require(len(selections) <= 32 and len({item.id for item in selections}) == len(selections), "Ungültige Komponentenauswahl.")
    components, destinations, total = [], set(), 0
    for selection in sorted(selections, key=lambda item: item.id):
        require(selection.id not in LOCAL_ONLY_COMPONENTS, "Lokale Experimentalkomponente ist vom Imagebau ausgeschlossen: " + selection.id)
        component = read_archive(selection, check_cancel)
        for path, (_, data) in component.files.items():
            require(not conflicts(destinations, path), "Ausgewählte Komponenten überschreiben dieselben Pfade.")
            destinations.add(path)
            total += len(data)
        require(total <= MAX_SELECTED, "Ausgewählte Komponenten sind zusammen zu groß.")
        components.append(component)
    if any(needs_cli(item) for item in components):
        core = next((item for item in components if item.selection.id == "auto-cli"), None)
        require(core is not None and "usr/local/bin/auto" in core.files, "Für auto-Unterbefehle muss auto-cli mit ausgewählt werden.")
    validate_dependencies(components)
    return tuple(components)


def locks(components):
    return [item.selection.lock() for item in components]


def required_packages(components):
    names = {package for item in components for package in item.manifest["packages"]}
    if components:
        names.update(("python3", "xdg-user-dirs"))
    return tuple(sorted(names))


def catalog(folder):
    directory = Path(folder)
    require(not directory.is_symlink() and directory.is_dir(), "Komponentenordner fehlt oder ist ein Symlink.")
    archives = []
    for archive in sorted(directory.glob("*.tar.gz")):
        match = re.fullmatch(f"({ID})-({VERSION})\\.tar\\.gz", archive.name)
        if match is not None and match[1] in LOCAL_ONLY_COMPONENTS:
            continue
        archives.append(archive)
    require(len(archives) <= 64, "Komponentenordner enthält zu viele Archive.")
    newest = {}
    for archive in archives:
        require(not archive.is_symlink(), "Komponentenarchiv darf kein Symlink sein.")
        match = re.fullmatch(f"({ID})-({VERSION})\\.tar\\.gz", archive.name)
        require(match is not None, "Komponentenarchiv benötigt einen Namen im Format ID-Version.tar.gz.")
        checksum = archive.with_name(archive.name + ".sha256")
        require(not checksum.is_symlink() and checksum.is_file() and checksum.stat().st_size <= 1024, "Lokale SHA-256-Datei für Komponente fehlt.")
        text = checksum.read_text(encoding="ascii").strip()
        parsed = re.fullmatch(r"([0-9a-f]{64})  (.+)", text)
        require(parsed is not None and parsed[2] == archive.name, "Ungültige lokale Komponentenprüfsumme.")
        selection = Selection(match[1], match[2], parsed[1], str(archive.resolve()))
        component = read_archive(selection, require_docs=False)
        previous = newest.get(selection.id)
        if previous is None or tuple(map(int, selection.version.split("."))) > tuple(map(int, previous.selection.version.split("."))):
            newest[selection.id] = component
    for component in newest.values():
        validate_manifest(component.manifest)
    # A folder can contain independently usable but incompatible packages.
    # Show their requirements; reject an incompatible actual selection before build.
    validate_dependencies(tuple(newest.values()), require_all=False, check_versions=False)
    return [newest[key].summary() for key in sorted(newest)]


def install(build, components):
    require(not any(item.selection.id in LOCAL_ONLY_COMPONENTS for item in components),
            "Lokale Experimentalkomponenten sind vom Imagebau ausgeschlossen.")
    if not components:
        return
    root = Path(build.root).resolve()
    require(root != Path("/") and (root / "etc/os-release").is_file(), "Komponenten benötigen eine eingehängte Imagekopie.")
    payload = {path: value for component in components for path, value in component.files.items()}
    source = Path(__file__).resolve().parents[1] / "deployment/components"
    internal = {
        # Repository templates can be checked out with Windows line endings;
        # the executable shebang in the Linux image must end with LF.
        "usr/local/libexec/pi4-component-docs": (0o755, (source / "pi4-desktop-help").read_text(encoding="utf-8").encode("utf-8")),
        "etc/systemd/system/pi4-component-docs.service": (0o644, (source / "pi4-component-docs.service").read_text(encoding="utf-8").encode("utf-8")),
    }
    cheat_payload = cheatsheets.payload()
    internal.update(cheat_payload)
    require(not any(conflicts(payload, path) for path in internal), "Komponente überschreibt Builder-Dokumentationsdateien.")
    docs = [{"id": item.selection.id, "language": lang, "sha256": hashlib.sha256(item.files[f"{HELP}/{lang}/{item.selection.id}.txt"][1]).hexdigest()}
            for item in components for lang in ("de", "en")]
    index = "usr/local/share/automations/help/selected-docs.json"
    require(not conflicts(payload, index), "Komponente überschreibt den Dokumentationsindex.")
    internal[index] = (0o644, (json.dumps(docs, sort_keys=True, indent=2) + "\n").encode())
    payload.update(internal)
    # Preflight every path before writing; never traverse image symlinks or
    # replace a file provided by the pinned base, APT or the core builder.
    for relative in payload:
        current = root
        for part in PurePosixPath(relative).parts:
            current /= part
            require(not current.is_symlink(), "Komponentenziel enthält einen Symlink: " + relative)
            if current.exists() and current != root / relative:
                require(current.is_dir(), "Komponentenziel kollidiert mit einer Datei: " + relative)
        require(not current.exists(), "Komponente würde eine vorhandene Imagedatei überschreiben: " + relative)
    if AUTO_LAUNCHER in payload:
        # A package can own a path even when its file has been removed. Also
        # check the pre-/usr-merge spelling. Query each path separately: dpkg
        # can return 1 for multiple patterns when one matches and another does
        # not. For one fixed path only exit 1 means unowned; 0/2 must abort.
        for path in ("/usr/bin/auto", "/bin/auto"):
            build.chroot("/usr/bin/dpkg-query", "--search", path, accepted=(1,))
    for relative, (mode, data) in payload.items():
        build.check_cancel()
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
        if relative == AUTO_LAUNCHER:
            os.chown(target, 0, 0)
        target.chmod(mode)
    if any(item.selection.id == "tor-control" for item in components):
        # APT's policy-rc.d blocks installation-time start only. The package's
        # generator may recreate default-instance Wants at boot; masks also
        # cover that path. Our optional runtime starts its own explicit unit.
        units = ("tor.service", "tor@.service", "tor@default.service")
        build.chroot("systemctl", "disable", *units)
        build.chroot("systemctl", "mask", *units)
    if any(item.selection.id == "wifi-control" and
           "etc/systemd/system/automations-wifi-policy.service" in item.files for item in components):
        build.chroot("systemd-analyze", "verify", "automations-wifi-policy.service")
        build.chroot("systemctl", "enable", "automations-wifi-policy.service")
    build.chroot("systemd-analyze", "verify", "pi4-component-docs.service")
    build.chroot("systemctl", "enable", "pi4-component-docs.service")
    return cheatsheets.summary(cheat_payload)
