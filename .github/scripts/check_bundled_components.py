#!/usr/bin/env python3
"""Verify the public locked default/fan bundles in disposable Linux fixtures.

No Kali image, package cache, payload program or service is opened or executed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from builder import components, defaults
from tools import check_component_sets as fixtures


DEFAULT_IDS = {
    "anonymity-runtime", "ap-control", "auto-cli", "awus036acm",
    "cert-control", "hotspot-control", "share-control", "ssh-control",
    "tor-control", "wifi-control",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "posix" or os.geteuid() != 0:
        parser.error("Linux root is required for temporary ownership/mode checks.")

    results = []
    for include_fan, name in ((False, "default-ten"), (True, "default-with-fan")):
        selections = defaults.selections(include_fan, root=ROOT)
        expected = DEFAULT_IDS | ({"fan-control"} if include_fan else set())
        if {item.id for item in selections} != expected:
            raise ValueError("The bundled selection does not match the default/fan contract.")
        # The real loader checks locked outer hashes, manifests, inner file
        # hashes/modes, destination conflicts and the dependency/version graph.
        components.load_selected(selections)
        result = fixtures.verify_set(name, selections)
        calls = [tuple(call["args"]) for call in result["recorded_chroot_calls"]]
        required = {
            ("systemctl", "mask", "tor.service", "tor@.service", "tor@default.service"),
            ("systemd-analyze", "verify", "automations-wifi-policy.service"),
            ("systemctl", "enable", "automations-wifi-policy.service"),
        }
        if not required.issubset(calls):
            raise ValueError("The selected Tor masks or Wi-Fi startup policy are missing.")
        results.append(result)

    report = {
        "passed": True,
        "kind": "locked-default-component-filesystem-fixture",
        "component_lock_sha256": hashlib.sha256((ROOT / "components.lock.json").read_bytes()).hexdigest(),
        "sets": results,
        "limits": [
            *fixtures.LIMITS,
            "Only the ten locked defaults and optional fan are assembled; no proxy or legacy archive catalog.",
            "No component runtime, systemd command, network operation or component test suite is executed.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("PASS: ten locked defaults and eleven components with optional fan; temporary filesystem fixtures only.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
