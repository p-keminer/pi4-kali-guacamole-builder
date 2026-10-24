#!/usr/bin/env python3
"""Validate or deliberately refresh the offline German reference collection."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import re
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from builder import cheatsheets

HEADERS = ("TOOL:", "KATEGORIE:", "ZWECK:", "VORAUSSETZUNGEN:", "GRUNDLAGEN:",
           "PLATZHALTER:", "SCHNELLSTART:", "BEISPIELE:", "FORTGESCHRITTEN:",
           "OPTIONEN:", "AUSGABEN LESEN:", "FEHLERDIAGNOSE:", "ARBEITSABLAUF:",
           "GRENZEN:", "HILFE:", "QUELLEN:")
GUIDES = cheatsheets.GUIDES


def tool_info(path):
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    occurrences = [[i for i, line in enumerate(lines) if line.startswith(header)]
                   for header in HEADERS]
    if any(len(found) != 1 for found in occurrences):
        raise ValueError(path.name + ": fehlender oder doppelter Abschnitt")
    positions = [found[0] for found in occurrences]
    if positions != sorted(set(positions)):
        raise ValueError(path.name + ": fehlender oder falsch geordneter Abschnitt")
    for number, header in enumerate(HEADERS[2:-1], start=2):
        if not any(line.strip() for line in lines[positions[number] + 1:positions[number + 1]]):
            raise ValueError(path.name + ": leerer Abschnitt " + header)
    # Examples are deliberately spread from first steps to complete workflows.
    # There is no upper line/example limit: the tool's substance sets the scope.
    commands = []
    for i, line in enumerate(lines):
        if line.startswith("  $ "):
            if not any(previous.lstrip().startswith("#") for previous in lines[max(0, i-3):i]):
                raise ValueError(path.name + ": Beispiel ohne Erklärung")
            commands.append(line[4:])
        elif commands and commands[-1].endswith("\\"):
            commands[-1] += "\n" + line.strip()
    if not commands:
        raise ValueError(path.name + ": keine erklärten Aufrufe")
    if not re.search(r"^\s*https://\S+$", text[ text.index("QUELLEN:"): ], re.M):
        raise ValueError(path.name + ": offizielle Quelle fehlt")
    if "Geprüft: 2026-10-23" not in text:
        raise ValueError(path.name + ": Prüfdatum fehlt")
    return {"name": path.name, "title": lines[positions[0]][5:].strip(),
            "category": lines[positions[1]][10:].strip(), "commands": commands}


def index_text(tools):
    lines = ["INHALTSVERZEICHNIS: Deutsche Kali-Lern- und Nachschlagesammlung", "VERSION: 2026-10-23",
             f"UMFANG: {len(tools)} Werkzeuge + 5 Orientierungsblätter", "",
             "00-start.txt             Lesen, Suchen, Platzhalter und Versionen",
             "02-arbeitsablaeufe.txt    Typische Untersuchungsabläufe",
             "03-begriffe.txt          Fachbegriffe auf Deutsch erklärt",
             "04-probleme.txt          Einstieg über Fragen und Symptome", "",
             "TOOLDATEIEN NACH KATEGORIE:"]
    for category in sorted({tool["category"] for tool in tools}):
        lines.extend(("", "KATEGORIE: " + category))
        for tool in sorted((tool for tool in tools if tool["category"] == category),
                           key=lambda tool: tool["name"]):
            lines.append(f"  {tool['name']:<24} {tool['title']}")
    lines.extend(("", "SUCHBEISPIELE:", "  $ grep -nHi -- 'DNS' *.txt",
                  "  $ less -p 'BEISPIELE:' nmap.txt", ""))
    return "\n".join(lines).encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Index und Hashmanifest neu erzeugen")
    parser.add_argument("--shell-syntax", action="store_true", help="Beispiele mit bash -n parsen; nie ausführen")
    args = parser.parse_args()
    folder = REPO / "cheatsheets/de"
    tools = [tool_info(path) for path in sorted(folder.glob("*.txt")) if path.name not in GUIDES]
    index = index_text(tools)
    if args.refresh:
        (folder / "01-index.txt").write_bytes(index)
        files = [{"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                 for path in sorted(folder.iterdir())]
        (REPO / "cheatsheets/manifest.json").write_text(json.dumps(
            {"schema_version": 1, "language": "de", "files": files}, indent=2) + "\n",
            encoding="utf-8", newline="\n")
    if (folder / "01-index.txt").read_bytes() != index:
        raise ValueError("Inhaltsverzeichnis ist veraltet; --refresh nach geprüften Änderungen verwenden.")
    files = cheatsheets.payload()
    if not GUIDES <= {path.name for path in folder.iterdir()}:
        raise ValueError("Orientierungsblätter fehlen.")
    for name, marker in (("03-begriffe.txt", "BEGRIFF:"), ("04-probleme.txt", "FRAGE:")):
        text = (folder / name).read_text(encoding="utf-8")
        if not any(line.startswith(marker) for line in text.splitlines()):
            raise ValueError(name + ": Suchanker fehlen.")
        references = re.findall(r"\b([a-z0-9][a-z0-9.-]*\.txt)\b", text)
        if any(not (folder / reference).is_file() for reference in references):
            raise ValueError(name + ": Verweis auf fehlendes Werkzeugblatt.")
    if args.shell_syntax:
        environment = dict(os.environ)
        environment.pop("BASH_ENV", None)
        for tool in tools:
            for command in tool["commands"]:
                parsed = subprocess.run(["bash", "--noprofile", "--norc", "-n"],
                                        input=command + "\n", text=True, encoding="utf-8",
                                        capture_output=True, env=environment, timeout=10)
                if parsed.returncode:
                    raise ValueError(tool["name"] + ": " + parsed.stderr.strip())
    print(json.dumps({**cheatsheets.summary(files),
                      "examples": sum(len(tool["commands"]) for tool in tools),
                      "shell_syntax_checked": args.shell_syntax,
                      "example_commands_executed": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
