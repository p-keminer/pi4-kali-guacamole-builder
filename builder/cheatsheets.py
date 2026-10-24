"""Verified, offline German tool reference files for the desktop help folder."""
import hashlib
import json
from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[1]
DESTINATION = "usr/local/share/automations/help"
NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,79}\.txt\Z")
GUIDES = frozenset({"00-start.txt", "01-index.txt", "02-arbeitsablaeufe.txt",
                    "03-begriffe.txt", "04-probleme.txt"})


def require(condition):
    if not condition:
        raise ValueError("Ungültige Cheatsheet-Sammlung.")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def payload(root=REPO):
    """Take one verified snapshot; no downloads or example commands run."""
    source = Path(root) / "cheatsheets"
    manifest = source / "manifest.json"
    require(not source.is_symlink() and not (source / "de").is_symlink()
            and not manifest.is_symlink() and manifest.is_file()
            and manifest.stat().st_size <= 262144)
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("Ungültige Cheatsheet-Sammlung.") from error
    require(isinstance(data, dict) and set(data) == {"schema_version", "language", "files"}
            and type(data["schema_version"]) is int and data["schema_version"] == 1
            and data["language"] == "de" and isinstance(data["files"], list)
            and 0 < len(data["files"]) <= 512)
    files, names = {}, set()
    for entry in data["files"]:
        require(isinstance(entry, dict) and set(entry) == {"name", "sha256"})
        name, digest = entry["name"], entry["sha256"]
        require(isinstance(name, str) and NAME.fullmatch(name) and ".." not in name
                and name not in names and isinstance(digest, str)
                and re.fullmatch(r"[0-9a-f]{64}", digest))
        names.add(name)
        path = source / "de" / name
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 65536)
        try:
            content = path.read_bytes()
            text = content.decode("utf-8")
        except (OSError, UnicodeError) as error:
            raise ValueError("Ungültige Cheatsheet-Sammlung.") from error
        require(text.strip() and content.endswith(b"\n") and b"\r" not in content
                and not any(character in content for character in (b"\0", b"\x1b"))
                and not content.startswith(b"\xef\xbb\xbf")
                and hashlib.sha256(content).hexdigest() == digest)
        files[f"{DESTINATION}/cheatsheets/{name}"] = (0o644, content)
    require(sum(len(value[1]) for value in files.values()) <= 4 * 1024 * 1024)
    # Reject omissions as well as corruption: the index is the entire public set.
    require({path.name for path in (source / "de").iterdir()} == names)
    index = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("utf-8")
    files[f"{DESTINATION}/cheatsheets.json"] = (0o644, index)
    return files


def summary(files):
    index = files[f"{DESTINATION}/cheatsheets.json"][1]
    entries = json.loads(index)["files"]
    return {"language": "de", "files": len(entries),
            "tools": sum(entry["name"] not in GUIDES for entry in entries),
            "index_sha256": hashlib.sha256(index).hexdigest(),
            "desktop_path": "help/cheatsheets"}
