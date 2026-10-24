"""Native geometry regression from a verified local release; no GTK or downloads."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = {"initial-render-before-notify": 87, "completion-before-notify": 87,
             "two-quick-resizes": 87, "spanning-current-union": 87,
             "manager-first": 0, "unchanged": 0}


def function(source, signature):
    """The complete pinned functions have balanced braces, including comments."""
    start = source.index(signature)
    brace = source.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        if source[end] == "{":
            depth += 1
        if source[end] == "}":
            depth -= 1
        end += 1
    return source[start:end] + "\n"


def check(archive_path):
    lock = json.loads((ROOT / "deployment/remote/runtime.lock.json").read_text(encoding="utf-8"))
    pin = lock["xfdesktop"]
    archive_name = f"xfdesktop-{pin['version']}.tar.bz2"
    artifact = next(item for item in lock["artifacts"] if item["file"] == archive_name)
    patch = ROOT / "deployment/remote/xfdesktop-current-geometry.patch"
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == artifact["digest"], "Source archive hash mismatch"
    assert hashlib.sha256(patch.read_bytes()).hexdigest() == pin["patch_sha256"], "Backport hash mismatch"
    member = f"xfdesktop-{pin['version']}/src/xfdesktop-backdrop-manager.c"
    with tarfile.open(archive_path) as archive:
        assert archive.getmember(member).isfile(), "Expected ordinary source member"
        original = archive.extractfile(member).read()
    assert hashlib.sha256(original).hexdigest() == pin["source_file_sha256"], "Manager source hash mismatch"
    fixture = (ROOT / "tests/fixtures/xfdesktop-geometry.c").read_text(encoding="utf-8")
    result = {"scope": "Actual native create_backdrop/notify_complete functions; GLib/GTK/renderer boundaries stubbed. No GTK or Pi acceptance.",
              "cases": {}}
    with tempfile.TemporaryDirectory(prefix="pi4-xfdesktop-geometry-") as temporary:
        work = Path(temporary)
        (work / "src").mkdir()
        manager = work / "src/xfdesktop-backdrop-manager.c"
        manager.write_bytes(original)
        subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-d", str(work), "-i", str(patch)],
                       check=True, capture_output=True, timeout=10)
        modified = manager.read_bytes()
        assert hashlib.sha256(modified).hexdigest() == pin["patched_file_sha256"], "Patched manager hash mismatch"
        for variant, data in (("original", original), ("patched", modified)):
            source = data.decode("utf-8")
            functions = function(source, "static void\nnotify_complete(") + function(source, "static void\ncreate_backdrop(")
            signature = ("static GdkRectangle *\nmonitor_get_device_geometry(" if variant == "original"
                         else "static void\ncompute_spanning_geometry(")
            functions = function(source, signature) + functions
            c_file, binary = work / (variant + ".c"), work / variant
            c_file.write_text(fixture.replace("/* EXTRACTED_FUNCTIONS */", functions), encoding="utf-8")
            # Some boundary stubs are deliberately unused by the original source.
            compiled = subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                                       str(c_file), "-o", str(binary)], capture_output=True, text=True, timeout=30)
            assert compiled.returncode == 0, compiled.stderr
            result["cases"][variant] = {}
            for scenario, before in SCENARIOS.items():
                process = subprocess.run([str(binary), scenario], capture_output=True, text=True, timeout=5)
                result["cases"][variant][scenario] = process.returncode
                expected = before if variant == "original" else 0
                assert process.returncode == expected, (variant, scenario, expected, process.returncode, process.stderr)
    result["success"] = True
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Local pinned xfdesktop-4.20.2.tar.bz2; never downloaded")
    arguments = parser.parse_args()
    print(json.dumps(check(arguments.archive), indent=2))
