# Mitgelieferte Automations

Diese Archive enthalten die geprüften Automations-Quellen aus dem separaten
Automations-Repository, nicht ein Kali-Image oder persönliche Konfiguration.
`../components.lock.json` bindet jede Version und SHA-256-Prüfsumme.

Für das öffentliche Repository werden genau die elf gebundenen Quellarchive
benötigt: zehn Standardkomponenten und der optionale Lüfter. Ältere lokale
Archivversionen sowie separate JSON-/SHA-256-Exportbelege werden über die
Git-Ignore-Regeln ausgeschlossen und bleiben lokal erhalten. Das verbindliche
Manifest ist im jeweiligen Archiv enthalten; sein äußerer Hash steht im Lock.

Alle Einträge werden automatisch eingebunden; `fan-control` nur nach Auswahl
der Lüftersteuerung. Proxyexperimente sind ausgeschlossen. Die Archive werden
vor dem Bau mit den bestehenden Inhalts-, Rechte- und Abhängigkeitsprüfungen
geprüft. Beim Lesen werden keine Skripte oder Installationshooks ausgeführt.

Für Erweiterungen zunächst die Quellen im Automations-Repo pflegen und das
geprüfte Quellpaket sowie den passenden Lock gemeinsam aktualisieren. Keine
beliebigen Pakete aus einem Ordner und keine dynamische latest-Auswahl.
Die ursprünglichen README-, Manifest- und DE/EN-Dokumente bleiben in den
Archiven erhalten; für die eigenen Automations gilt die MIT-Hauptlizenz.
