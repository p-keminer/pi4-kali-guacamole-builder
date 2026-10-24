#!/usr/bin/env python3
"""Check locked component sets using the builder installer in temporary fixtures.

No image download, APT transaction, chroot command or component payload runs.
Use Linux as root for real payload ownership/mode checks in the temporary tree.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from builder import cheatsheets, components


GROUPS = {
    "network": ("ap-control", "awus036acm", "wifi-control", "share-control", "hotspot-control", "ssh-control"),
    "privacy": ("tor-control", "ssh-control"),
}
CHOICES = ("baseline", "individual", "network", "privacy", "all")
LIMITS = [
    "Temporary filesystem assembly only; no complete Kali image or ARM boot.",
    "APT ownership and systemd commands are recorded, not executed.",
    "No package availability, service startup, hardware or live routing acceptance.",
]


def dependency_set(catalog, requested):
    selected, pending = set(), set()

    def visit(identifier):
        if identifier not in catalog:
            raise ValueError("Missing required component: " + identifier)
        if identifier in pending:
            raise ValueError("Component dependency cycle detected.")
        if identifier in selected:
            return
        pending.add(identifier)
        for dependency in catalog[identifier]["requires"]:
            visit(dependency)
        pending.remove(identifier)
        selected.add(identifier)

    for identifier in requested:
        visit(identifier)
    return components.validate_selections([
        {key: catalog[identifier][key] for key in ("id", "version", "sha256", "archive")}
        for identifier in sorted(selected)
    ])


class FixtureBuild:
    """Only the installer's filesystem writes are real; commands are assertions."""
    def __init__(self, root):
        self.root = root
        self.calls = []

    def check_cancel(self):
        pass

    def chroot(self, *args, **kwargs):
        # Fail on any new installer action until explicitly reviewed here.
        units = ("tor.service", "tor@.service", "tor@default.service")
        allowed = {
            ("systemd-analyze", "verify", "pi4-component-docs.service"),
            ("systemctl", "enable", "pi4-component-docs.service"),
            ("systemd-analyze", "verify", "automations-wifi-policy.service"),
            ("systemctl", "enable", "automations-wifi-policy.service"),
            ("systemctl", "disable", *units), ("systemctl", "mask", *units),
        }
        package_lookup = args in {
            ("/usr/bin/dpkg-query", "--search", "/usr/bin/auto"),
            ("/usr/bin/dpkg-query", "--search", "/bin/auto"),
        }
        expected_options = {"accepted": (1,)} if package_lookup else {}
        if not (package_lookup or args in allowed) or kwargs != expected_options:
            raise ValueError("Unexpected fixture chroot operation: " + repr(args))
        self.calls.append({"args": args, "options": kwargs})


def verify_set(name, selections):
    selected = components.load_selected(selections)
    expected = {path: value for item in selected for path, value in item.files.items()}
    with tempfile.TemporaryDirectory(prefix="pi4-component-set-") as temporary:
        root = Path(temporary)
        # Representative protected core paths, not a substitute for APT/image checks.
        core = {"etc/os-release": b"ID=kali\n", "etc/nftables.conf": b"fixture core firewall\n",
                "etc/sudoers": b"fixture core sudo policy\n"}
        for relative, data in core.items():
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        build = FixtureBuild(root)
        components.install(build, selected)
        for relative, data in core.items():
            if (root / relative).read_bytes() != data:
                raise ValueError("Core fixture changed: " + relative)
        for relative, (mode, data) in expected.items():
            target = root / relative
            stat = target.stat()
            if (target.is_symlink() or target.read_bytes() != data or
                    stat.st_mode & 0o777 != mode or stat.st_uid != 0 or stat.st_gid != 0):
                raise ValueError("Installed payload mismatch: " + relative)
        index_path = root / "usr/local/share/automations/help/selected-docs.json"
        docs = json.loads(index_path.read_text(encoding="utf-8")) if selected else []
        expected_docs = {(item.selection.id, lang) for item in selected for lang in ("de", "en")}
        if len(docs) != len(expected_docs) or {(item["id"], item["language"]) for item in docs} != expected_docs:
            raise ValueError("The help index must contain exactly both languages for each selected component.")
        for item in docs:
            data = (root / components.HELP / item["language"] / (item["id"] + ".txt")).read_bytes()
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError("Installed help digest mismatch.")
        internal = {
            "usr/local/libexec/pi4-component-docs", "etc/systemd/system/pi4-component-docs.service",
            "usr/local/share/automations/help/selected-docs.json",
        } if selected else set()
        if selected:
            installed_cheatsheets = cheatsheets.payload()
            internal.update(installed_cheatsheets)
            for relative, (mode, content) in installed_cheatsheets.items():
                target = root / relative
                info = target.stat()
                if (target.is_symlink() or target.read_bytes() != content or
                        info.st_mode & 0o777 != mode or info.st_uid != 0 or info.st_gid != 0):
                    raise ValueError("Installed cheatsheet mismatch: " + relative)
        actual = {str(path.relative_to(root).as_posix()) for path in root.rglob("*") if path.is_file()}
        if actual != set(core) | set(expected) | internal or (not selected and build.calls):
            raise ValueError("Unexpected fixture content or baseline side effect.")
        return {"name": name, "passed": True, "locks": components.locks(selected),
                "packages": list(components.required_packages(selected)), "payload_files": len(expected),
                "help_documents": len(docs), "recorded_chroot_calls": build.calls}


def run_group(folder, group, expected_ids=None):
    catalog = {item["id"]: item for item in components.catalog(folder)}
    if not catalog:
        raise ValueError("No component archives found.")
    if expected_ids is not None:
        components.string_list(expected_ids, components.ID)
        if set(expected_ids) != set(catalog):
            raise ValueError("Downloaded component archives do not match the workflow catalog.")
    if group == "individual":
        requests = [(identifier, (identifier,)) for identifier in sorted(catalog)]
    elif group == "all":
        requests = [(group, tuple(sorted(catalog)))]
    elif group == "baseline":
        requests = [(group, ())]
    else:
        requests = [(group, GROUPS[group])]
    results = [verify_set(name, dependency_set(catalog, requested)) for name, requested in requests]
    return {"passed": True, "kind": "component-filesystem-fixture", "group": group,
            "sets": results, "limits": LIMITS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--group", choices=CHOICES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-catalog", type=Path, help="JSON component ID list from the package-build job")
    args = parser.parse_args()
    if os.name != "posix" or os.geteuid() != 0:
        parser.error("Run on Linux as root; only fresh temporary fixture directories are modified.")
    try:
        expected = components.decode_json(args.expected_catalog.read_bytes()) if args.expected_catalog else None
        report = run_group(args.archives, args.group, expected)
    except (ValueError, OSError) as error:
        report = {"passed": False, "group": args.group, "error": str(error), "limits": LIMITS}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{args.group}: {'PASS' if report['passed'] else 'FAIL'}; report: {args.output}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
