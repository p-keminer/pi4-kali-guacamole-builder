# Kali Pi 4 Builder

Ein kleiner lokaler Imagebuilder für einen Raspberry Pi 4 mit Kali Linux,
XFCE, Guacamole-Desktop und separater Guacamole-Shell. Das interne WLAN
stellt das geschützte Steuernetz bereit; der AWUS036ACM dient der Arbeit
in anderen Netzen.

**Stand: 17.10.2026 – erster Builder für das Steuer-WLAN in Prüfung.
Die Anmeldung auf dem echten Pi/Handy ist noch nicht abgenommen.**

Der aktuelle Arbeitsschritt umfasst ausschließlich Imagebau und WLAN-Anmeldung.
Guacamole, Zertifikate, Desktop/Shell und Sichtbarkeitsbefehle folgen danach.

## Aktuellen Builder starten

**Windows:** `Start-Builder.cmd` öffnen oder im Projektordner ausführen:

```powershell
py -3 -m builder.web
```

Benötigt werden Python 3 mit Tkinter und `py`-Starter sowie WSL2 mit einer Distribution
namens `Ubuntu-24.04`. Die unten genannten Linux-Bauwerkzeuge müssen dort vorhanden sein.
Die Imagebearbeitung erfolgt in WSL als root.

**Linux:** Im Projektordner `./Start-Builder.sh` starten. Der entsprechende direkte
Befehl lautet:

```sh
sudo python3 -m builder.web --no-browser
```

Die ausgegebene `http://127.0.0.1:…`-Adresse im normalen Desktop-Browser öffnen.
Rootrechte werden für Loop-Geräte, Mounts und die Imagebearbeitung benötigt; der
Browser selbst läuft nicht als root. Linux verwendet die lokalen Werkzeuge direkt,
ohne WSL. Für den Dateidialog wird eine grafische Sitzung mit Tkinter benötigt;
der vollständige Dateipfad kann auch direkt im Builder eingetragen werden.

Linux-Abhängigkeiten, am Beispiel Ubuntu 24.04 (unter Windows **innerhalb von WSL**):

```sh
sudo apt update
sudo apt install python3 python3-tk qemu-user-static util-linux fdisk mount e2fsprogs xz-utils
sudo systemctl restart systemd-binfmt
```

Auf einem x86-64-Baurechner muss `/proc/sys/fs/binfmt_misc/qemu-aarch64` anschließend
`enabled` und ein Flag `F` enthalten. Dadurch funktionieren die ARM64-Programme im
Chroot. Windows-/WSL-Bau und Linux-Serverstart sind geprüft; eine separate native
Linux-Desktop-Abnahme steht noch aus.

Die Oberfläche läuft ausschließlich auf `127.0.0.1`.
Paketdownloads benötigen beim Bauen Internet. Auf dem Pi ist für das Steuer-WLAN
kein Internet nötig.
Das gestartete Builder-Terminal während des Imagebaus geöffnet lassen.
Das Ordner-Icon öffnet den lokalen Dateidialog. Die Imagedatei wird dabei nicht im
Browser hochgeladen.

1. Das in [base-image.json](base-image.json) festgelegte offizielle Kali-Pi-ARM64-
   Image herunterladen und auswählen. Der Builder prüft seine SHA-256-Prüfsumme.
2. WLAN-Namen (Standard **Pi4**) und neue Steuergeräte eintragen: Bezeichnung,
   tatsächlich verwendete WLAN-MAC und jeweils ein eigenes WLAN-Passwort.
   Keine Komplexitätsregel; WPA2 benötigt 8–63 druckbare ASCII-Zeichen.
3. **Image erstellen**. Der Builder arbeitet auf einer Kopie und schreibt Image,
   Prüfsumme, Paketmanifest und Bauprotokoll in einen neuen Ordner unter `dist/`.
4. Erst ein vollständig erstelltes persönliches Image auf eine ausreichend große
   Karte flashen. Die Funkabnahme steht noch aus; Testimages mit Beispiel-MAC
   sind nicht für die Anmeldung eigener Handys bestimmt.

Für den aktuellen Bau sind mindestens 32-GB-Karten vorgesehen. Das Image ist rund
17,5 GB groß, vor Kompression; auf dem Baucomputer zusätzlich Platz für Basisimage,
Arbeitskopie und Ergebnis freihalten. Auf diesem Laptop wird die WSL-Platte auf C:
gespeichert und verbraucht dort ebenfalls Speicher.

Die erste Netzkonfiguration verwendet das interne Broadcom-WLAN als `ctrl0`,
Deutschland, Kanal 6, `10.78.0.1/24` und DHCP-Adressen `.20` bis `.99`. Sie bietet
zunächst keinen Internetzugang und keine Webseite. Eine Handy-Meldung über fehlendes
Internet ist deshalb erwartbar. Eine feste private WLAN-MAC ist möglich; eine bei
jeder Verbindung wechselnde MAC passt nicht zur hinterlegten Gerätezuordnung.

Passwörter werden nicht als persönliche Konfigurationsdatei gespeichert. Das
Image enthält die nötigen gerätebezogenen WPA-Schlüssel und ist daher privat zu
behandeln. Es gibt keinen allgemeinen WLAN-Ersatzschlüssel.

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

**Nächster Nachweis:** Der vollständige Testbau am Laptop ist bestanden. Das
persönliche Image mit iPhone/Laptop-Zugängen fertigstellen und anschließend
An-/Abmelden auf dem Pi und Handy prüfen.

## Gestaltung und Symbolquellen

Banner vom Benutzer bereitgestellt. Die Lucide-Symbole `eye` und `eye-off` wurden
aus der bisherigen lokalen Builder-Vorlage übernommen; `folder-open` und `plus`
stammen aus dem [offiziellen Lucide-Repository](https://github.com/lucide-icons/lucide/tree/main/icons),
abgerufen am 17.10.2026. Lizenz: [builder/assets/icons/LICENSE](builder/assets/icons/LICENSE).
Alle Dateien liegen lokal; keine CDN-Abhängigkeit zur Laufzeit.
