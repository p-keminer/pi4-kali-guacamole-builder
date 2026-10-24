"""Set device identity in the offline image, without changing the build host."""
from pathlib import Path
import re

from .config import validate_hostname


def install(build, name):
    name = validate_hostname(name)
    root = Path(build.root).resolve()
    if root == Path("/") or not (root / "etc/os-release").is_file():
        raise ValueError("Gerätename benötigt die eingehängte Kali-Imagekopie.")
    destinations = ("etc/hostname", "etc/hosts", "etc/cloud/cloud.cfg.d/99-pi4-hostname.cfg")
    for relative in destinations:
        path = root / relative
        if any(part.is_symlink() for part in (path, *path.parents) if part != root and root in part.parents):
            raise ValueError("Unsicherer Konfigurationspfad für den Gerätenamen.")
    old = (root / "etc/hostname").read_text(encoding="utf-8").strip()
    hosts = (root / "etc/hosts").read_text(encoding="utf-8")
    lines, found = [], False
    for line in hosts.splitlines(keepends=True):
        if re.match(r"^\s*127\.0\.1\.1(?:\s|$)", line):
            if found:
                raise ValueError("Mehrere lokale Gerätenamen-Zeilen; Basisimage prüfen.")
            found = True
            body, sep, comment = line.rstrip("\r\n").partition("#")
            aliases = [alias for alias in body.split()[1:]
                       if alias.lower() not in (old.lower(), name)
                       and not alias.lower().startswith(old.lower() + ".")]
            line = "127.0.1.1\t" + " ".join(dict.fromkeys([name, *aliases]))
            line += ("  #" + comment if sep else "") + "\n"
        lines.append(line)
    if not found:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append("127.0.1.1\t" + name + "\n")
    # Read and validate before any writes. NetworkManager's normal DHCP default
    # sends this persistent hostname unless a profile explicitly overrides it.
    build.write("etc/hostname", name + "\n")
    build.write("etc/hosts", "".join(lines))
    build.write("etc/cloud/cloud.cfg.d/99-pi4-hostname.cfg",
                "# Managed by the Pi4 image builder.\npreserve_hostname: true\nmanage_etc_hosts: false\n")
