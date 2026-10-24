# Deutsche Kali-Cheatsheets von Grundlagen bis zur Vertiefung

**140 ausführliche Werkzeugblätter mit 2.069 kommentierten Shellaufrufen und
grafischen Arbeitsabläufen**, dazu Einstieg,
Inhaltsverzeichnis, Arbeitsabläufe, Begriffe und Problemregister. Alle 145 Dateien
sind normaler UTF-8-Text mit LF-Zeilenenden: ohne Farbcodes, Tabellen oder
zusätzlichen Viewer.

- [Einstieg und Suche](de/00-start.txt)
- [Alle Werkzeuge nach Kategorie](de/01-index.txt)
- [Typische Arbeitsabläufe](de/02-arbeitsablaeufe.txt)
- [Begriffe verständlich erklärt](de/03-begriffe.txt)
- [Nach Fragen und Problemen suchen](de/04-probleme.txt)

Die Sammlung umfasst Linux-/Textwerkzeuge, Netzwerk und Protokolle, Webanalyse,
OSINT, WLAN, Dateien und Forensik, Reverse Engineering, Android, Dokumente,
Active Directory sowie eigene Passwort-/Protokollprüfungen. Sie ist eine
kuratierte Grundausstattung und kein Verzeichnis aller Kali-Pakete.

Die 89 Begriffsgruppen erklären deutsche und englische Suchwörter. Das
Problemregister führt über 61 typische Fragen direkt zu Erklärungen und den
passenden Blättern; ein Werkzeugname muss dafür nicht bekannt sein.

## Auf dem Pi

Bei neuen Builds wird die geprüfte Sammlung zusammen mit der Komponentenhilfe
installiert. Beim ersten Start kopiert der bestehende Hilfedienst sie in das
XDG-Desktopverzeichnis des Benutzers `kali`, dort nach **`help/cheatsheets`**.
Er benötigt keine Internetverbindung und startet keines der beschriebenen Tools.
Bereits vorhandene, veränderte Dateien werden nicht überschrieben.

```bash
cd "$(xdg-user-dir DESKTOP)/help/cheatsheets"
less 01-index.txt
less -p 'BEISPIELE:' nmap.txt
grep -nHi -- 'DNS' *.txt
grep -nH -- '-sV' *.txt
head -n 20 tcpdump.txt
```

Ein bereits gestarteter Bau oder ein vorhandenes Image wird durch Änderungen
an dieser Sammlung nicht nachträglich erweitert.

## Aufbau und Quellen

Jedes Werkzeugblatt beginnt mit Zweck, Voraussetzungen, Grundbegriffen und
einem verständlichen Schnellstart. Darauf folgen kommentierte Beispiele und
fortgeschrittene Funktionen, Optionen mit ihrer Bedeutung, Ausgabeinterpretation,
konkrete Fehlerdiagnose und ein zusammenhängender Arbeitsablauf. Grenzen,
Hilfeaufrufe und offizielle Quellen vervollständigen jedes Blatt.
Die deutschen Texte und Übungen sind eigenständig formuliert und
stehen unter der [Projektlizenz](../LICENSE); vollständige fremde Handbücher
werden nicht eingebettet oder umetikettiert.


## Pflege und Offlineprüfung

```bash
# Struktur, vollständigen Dateisatz, Kodierung und SHA-256 prüfen
python3 tools/check_cheatsheets.py

# Zusätzlich nur die Shellsyntax parsen; kein Beispiel wird ausgeführt
python3 tools/check_cheatsheets.py --shell-syntax

# Nach bewusst geprüften Textänderungen Index und Hashmanifest erneuern
python3 tools/check_cheatsheets.py --refresh
```

`manifest.json` enthält den vollständigen Dateisatz und die SHA-256-Prüfsummen.
Der Builder prüft ihn vor dem Kopieren; der Hilfedienst prüft die im Image
installierten Dateien erneut. Das Ausgabemanifest eines neuen Images hält
Datei-/Toolzahl, Zielpfad und Indexhash unter `desktop_help` fest.
Die CI prüft dieselben Quellen sowie Kopie, Eigentümer und das Verhalten bei
beschädigten Dateien oder veränderten Benutzerdateien in temporären Fixtures.
