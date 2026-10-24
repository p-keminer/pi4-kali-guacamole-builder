# GitHub-Actions-Prüfumfang

`workflows/component-contract.yml` prüft öffentliche Quellen auf einem frischen
GitHub-Runner mit `ubuntu-24.04`. Der Workflow liest keine Repository-Secrets und
benötigt keine persönlichen Images, Konfigurationen, Zertifikate oder Paketcaches.
Er erzeugt und veröffentlicht kein Image. Nur Testlogs und der Komponentenbericht
werden für 14 Tage als Workflow-Artefakte aufbewahrt.

Die sechs unabhängigen Gruppen prüfen:

- Archivvalidierung und Installationsverträge mit künstlichen Komponenten;
- 140 deutsche Toolblätter samt fünf Orientierungsdateien: vollständiger
  Dateisatz, SHA-256, UTF-8/LF, Abschnittsstruktur, kommentierte Beispiele und
  reine Shellsyntaxprüfung mit `bash -n`; die Beispiele werden nie ausgeführt;
- die tatsächlich in `components.lock.json` gebundenen zehn Standardkomponenten
  sowie dieselbe Auswahl mit `fan-control`, einschließlich Archiv-/Inhaltshashes,
  Modi, Abhängigkeiten, Mindestversionen und Installation in temporäre Verzeichnisse;
- Konfiguration, Hostname, Netzwerkvorlagen, Tastaturlayout, Lüfter, Generator-Maske,
  Zertifikate und ausgewählte Desktop-/Web-Installationsgrenzen;
- Eingaben und die echte Builder-DOM im vorhandenen Headless-Chrome, einschließlich
  Sprachwechsel, Hostname, Standardauswahl und optionalem Lüfter;
- Paketlock- und Treiberquellprüfung anhand künstlicher Dateien;
- Abbruch, Fehlerweitergabe, Aufräumen und eine kleine XZ-Runde des Imageworkers;
- native FAT32-Kandidatenprüfungen mit dosfstools an temporären Dateien:
  ausschließlich bekannte Dirty-Statusbits ändern, andere Schäden und
  Bootsektorabweichungen vor jeder Änderung abweisen.

Die echte Komponenten-Assembly führt weder Payloads noch chroot-/systemd-Befehle
aus. CI und der direkte Toolaufruf verwenden dieselbe strikte Fixture aus
`tools/check_component_sets.py`, einschließlich der zwei aufgezeichneten
Prüf-/Enable-Aufrufe für `automations-wifi-policy.service`. Unbekannte Befehle,
zusätzliche Optionen und insbesondere Dienststarts bleiben Fehler.
Die Assembly prüft auch die kopierten Cheatsheets byteweise; temporäre
Desktop-Fixtures prüfen Eigentümer, Symlinkgrenzen und erhaltene Benutzeränderungen.
Tor-Vendormasken und die Wi-Fi-Policy
müssen in beiden vollständigen Auswahlen vorkommen. Proxy-Experimente und alte,
nicht mehr gebundene Archivversionen gehören nicht zum geprüften Bundle.

Die Workergruppe läuft ohne root; ihre rootpflichtigen Image-Preflights bleiben
ausdrücklich übersprungen, ebenso die rootpflichtige FAT-Loop-/Mountintegration.
Die Workergruppe installiert dosfstools über das Ubuntu-APT des Runners.
Es gibt keinen Kali-APT-Bezug, echten Imagebau, Mount,
ARM64-Boot, Pi-/GPIO-/WLAN-/Tor-Livetest oder Windows-/WSL-Abnahme. Der Browser
arbeitet mit einem künstlichen Build-Endpunkt. Ein grüner Workflow ersetzt weder
den manuellen Imagebau noch die anschließende gemeinsame Hardwareabnahme.

Der Workflow nutzt nur `contents: read` und speichert keine Checkout-Zugangsdaten.
Actions sind auf vollständige, gegen die offiziellen Releases geprüfte SHAs
gebunden:

- [checkout v7.0.1](https://github.com/actions/checkout/releases/tag/v7.0.1):
  `3d3c42e5aac5ba805825da76410c181273ba90b1`
- [upload-artifact v7.0.2](https://github.com/actions/upload-artifact/releases/tag/v7.0.2):
  `cf430e030ddbb5b0abf93d22962f4752f3646cd9`

Runner und mitgelieferte Werkzeuge:
[GitHub-Runnerreferenz](https://docs.github.com/en/actions/reference/runners/github-hosted-runners),
[Ubuntu-24.04-Softwareliste](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md).
Die Software des Runner-Images wird von GitHub aktualisiert; es ist kein eingefrorenes
Kali- oder ARM64-Abbild.
