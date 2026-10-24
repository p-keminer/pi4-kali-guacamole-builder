"""Built-in, checksum-locked Automations; no component picker in the UI."""
import json
from pathlib import Path
import re

from . import components, packages

REPO = Path(__file__).resolve().parents[1]


def selections(include_fan=False, *, root=REPO):
    if type(include_fan) is not bool:
        raise ValueError("Ungültige Lüfterauswahl.")
    root = Path(root).resolve()
    try:
        data = components.decode_json((root / "components.lock.json").read_bytes())
        components.require(isinstance(data, dict) and set(data) == {"schema_version", "components"}
                           and type(data["schema_version"]) is int and data["schema_version"] == 1,
                           "Ungültige mitgelieferte Komponentenliste.")
        rows = data["components"]
        components.require(isinstance(rows, list) and 0 < len(rows) <= 32,
                           "Ungültige mitgelieferte Komponentenliste.")
        resolved = []
        for item in rows:
            components.require(isinstance(item, dict) and set(item) == {"id", "version", "sha256", "archive"},
                               "Ungültige mitgelieferte Komponentenliste.")
            expected = f"components/{item['id']}-{item['version']}.tar.gz"
            components.require(item["archive"] == expected and re.fullmatch(
                r"components/[a-z0-9.-]+\.tar\.gz", expected) is not None,
                "Ungültiger mitgelieferter Komponentenpfad.")
            path = root / expected
            components.require(not (root / "components").is_symlink() and not path.is_symlink()
                               and path.resolve().is_relative_to(root / "components"),
                               "Ungültiger mitgelieferter Komponentenpfad.")
            resolved.append({**item, "archive": str(path)})
        # Validate the entire lock, including duplicates and excluded experiments.
        locked = components.validate_selections(resolved)
        components.require(any(item.id == "fan-control" for item in locked),
                           "Mitgelieferte Lüfterkomponente fehlt.")
        return tuple(item for item in locked if include_fan or item.id != "fan-control")
    except (OSError, KeyError, TypeError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("Mitgelieferte Komponenten fehlen oder sind ungültig.") from error


def cached_packages(base_hash, selected, *, include_remote=True, cache=REPO / "cache"):
    """Reuse only an exactly matching, fully verified cache; otherwise use APT."""
    cache = Path(cache)
    expected = components.locks(selected)
    required = list(packages.required_packages(include_remote, components=selected))
    candidates = set(cache.glob("*/packages.json")) | set(cache.glob("*/packages/packages.json"))
    for manifest in sorted(candidates, key=lambda path: path.parent.name, reverse=True):
        if manifest.is_symlink() or manifest.parent.is_symlink():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("base_sha256") != base_hash:
            continue
        if data.get("components", []) != expected or data.get("required") != required:
            continue
        # A broken matching cache is a visible error, never an unverified input.
        packages.read_bundle(manifest.parent, base_hash, include_remote=include_remote, components=selected)
        return manifest.parent
    return None
