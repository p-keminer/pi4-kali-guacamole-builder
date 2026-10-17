# Kali Pi 4 Builder

Ein kleiner lokaler Imagebuilder für einen Raspberry Pi 4 mit Kali Linux,
XFCE, Guacamole-Desktop und separater Guacamole-Shell. Das interne WLAN
stellt das geschützte Steuernetz bereit; der AWUS036ACM dient der Arbeit
in anderen Netzen.

**Stand: 17.10.2026 – Projekt und Plan angelegt; noch keine Implementierung
und kein gebautes oder auf Hardware geprüftes Image.**

## Vereinbarter Ablauf

Offizielles Kali-Image auswählen → Steuergeräte und Zugangsdaten eintragen →
lokal angepasstes Image erzeugen → flashen → Steuernetz verbinden →
Zertifikat einmal herunterladen und vertrauen → Desktop oder Shell im Browser öffnen.

Die Sichtbarkeit wird später mit `wifi visible` und `wifi invisible` umgeschaltet.
Sie ist kein Eingabefeld im Imagebuilder. Ein frisch eingerichtetes System startet sichtbar.

## Hardware und Bauumgebung

| Bestandteil | Zweck / Nachweis vor dem ersten Build |
| --- | --- |
| Raspberry Pi 4 mit internem WLAN | Kali ARM64 und Steuernetz; RAM des tatsächlich verwendeten Pi dokumentieren |
| ALFA AWUS036ACM | Externes Arbeits-WLAN; vorhandener Adapter mit MT7612U / mt76x2u |
| microSD und Kartenleser | Kapazität für das konkrete Kali-Image, Ergänzungen und Arbeitsdaten prüfen |
| Geeignetes Pi-Netzteil und Kühlung | Stabilität mit Desktoplast und angeschlossenem USB-Adapter prüfen |
| Windows-Laptop mit Linux-Bauumgebung | Lokaler Builder; WSL2 als Ausgangspunkt, Eignung in Schritt 1 prüfen |
| Handy oder Laptop mit Browser | Steuergerät mit stabiler WLAN-MAC; Abnahme auf Laptop, iPhone und Samsung S6 |

## Dokumente

- [Projektplan und Module](docs/PLAN.md)
- [Testschritte und Abnahmestand](docs/TESTPLAN.md)
- [Verbindliche Entwicklungsregeln](AGENTS.md)

## Repository und Verteilung

Dieses Repository wird zunächst ausschließlich lokal entwickelt. Kein GitHub-Remote,
Upload oder Release ohne neuen ausdrücklichen Auftrag; die Veröffentlichung übernimmt
der Benutzer später selbst. Verteilt werden ausschließlich Builder, Vorlagen, Tests
und Dokumentation. Kali-Images werden von der offiziellen Quelle bezogen und nur lokal
bearbeitet. Persönliche Images, Zugangsdaten und private Schlüssel gehören nicht ins Git.

Grundlagen: [Kali auf dem Pi 4](https://www.kali.org/docs/arm/raspberry-pi-4/),
[Guacamole-Bedienung](https://guacamole.apache.org/doc/gug/using-guacamole.html),
[AWUS036ACM](https://docs.alfa.com.tw/Product/AWUS036ACM/).

**Nächster Schritt:** den begrenzten technischen Bauablauf aus Schritt 1 umsetzen,
sobald die Implementierung beauftragt ist.
