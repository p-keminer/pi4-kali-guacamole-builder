# Kali Pi 4 Builder

Ein kleiner lokaler Imagebuilder für einen Raspberry Pi 4 mit Kali Linux,
XFCE, Guacamole-Desktop und separater Guacamole-Shell. Das interne WLAN
stellt das geschützte Steuernetz bereit; der AWUS036ACM dient der Arbeit
in anderen Netzen.

**Stand: 18.10.2026 – Erster WLAN-Meilenstein abgeschlossen: korrigiertes Image
gebaut, unabhängig geprüft, verifiziert geflasht und frisch auf dem Pi gestartet.**

Das erste persönliche Image wurde geflasht und vollständig zurückgelesen; die
bisher verwendete Karte wurde anschließend separat korrigiert. Dort sind je drei Laptop-/
iPhone-Wiederanmeldungen und die gleichzeitige Verbindung bestätigt. Eine nicht
zugelassene MAC erhält auch mit richtigem Passwort keine autorisierte Verbindung.
Drei von drei Starts ohne LAN sind auf dieser Karte bestanden. Die temporäre
LAN-SSH-Diagnosefreigabe ist entfernt. Nach dem frischen Flash bestätigt der Benutzer
den Start ohne LAN: „Pi4“ sichtbar, iPhone verbunden und HDMI-Bild bleibt sichtbar.
Die wiederholten Anmeldungen und Negativtests betreffen den separat korrigierten
Stand vor diesem Flash; der abschließende Starttest betrifft das frisch gebaute Image.
Das neue Image liegt unter
`dist/build-wlan-fixed-20261018T002134Z/pi4-wlan.img.xz`; Prüfsumme und Prüfbericht
stehen im [Testplan](docs/TESTPLAN.md). Das alte komprimierte Image bleibt ohne Fix.
Guacamole, HTTPS und Desktop/Shell sind für v0.2 lokal vorbereitet, aber noch nicht
auf dem Pi installiert oder dort abgenommen. Sichtbarkeitsbefehle folgen später.

## Aktuellen Builder starten

**Windows:** `Start-Builder.cmd` öffnen oder im Projektordner ausführen:

```powershell
py -3 -m builder.web
```

Der normale Builder enthält jetzt Steuer-WLAN, Guacamole-Desktop und separate
Shell. Die vollständige Guacamole-Integration befindet sich in der Bau- und
Hardwareprüfung; der abgeschlossene WLAN-Teststand bleibt erhalten.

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
sudo apt install python3 python3-tk qemu-user-static util-linux fdisk mount e2fsprogs xz-utils dpkg patch openssl
sudo systemctl restart systemd-binfmt
```

Auf einem x86-64-Baurechner muss `/proc/sys/fs/binfmt_misc/qemu-aarch64` anschließend
`enabled` und ein Flag `F` enthalten. Dadurch funktionieren die ARM64-Programme im
Chroot. Windows-/WSL-Bau und Linux-Serverstart sind geprüft; eine separate native
Linux-Desktop-Abnahme steht noch aus.

Die Oberfläche läuft ausschließlich auf `127.0.0.1`.
Die gewählte Builder-Sprache bestimmt auch das Tastaturlayout im Image:
**DE** setzt Deutsch, **EN** Englisch (US), für Konsole und XFCE.
Ohne lokalen Paketordner benötigen Paketdownloads beim Bauen Internet. Auf dem Pi
ist für das Steuer-WLAN kein Internet nötig.
Das gestartete Builder-Terminal während des Imagebaus geöffnet lassen.
Das Ordner-Icon öffnet den lokalen Dateidialog. Die Imagedatei wird dabei nicht im
Browser hochgeladen.

1. Das in [base-image.json](base-image.json) festgelegte offizielle Kali-Pi-ARM64-
   Image herunterladen und auswählen. Der Builder prüft seine SHA-256-Prüfsumme.
2. Optional einmal **Pakete herunterladen** anklicken. Der Builder lädt die für
   diese Kali-Basis zusätzlich benötigten Pakete einschließlich ihrer Abhängigkeiten
   nach `cache/` und trägt den fertigen Paketordner ein. Dazu sind keine Steuergeräte
   oder Passwörter nötig. Ein vorhandener Ordner lässt sich über das Ordner-Icon oder
   seinen vollständigen Pfad auswählen. Ordner samt `packages.json` zusammen behalten.
3. WLAN-Namen (Standard **Pi4**) und neue Steuergeräte eintragen: Bezeichnung,
   tatsächlich verwendete WLAN-MAC und jeweils ein eigenes WLAN-Passwort.
   Keine Komplexitätsregel; WPA2 benötigt 8–63 druckbare ASCII-Zeichen.
   Das eigene **Guacamole-Passwort** ist im Builder änderbar, Standard
   `change-me-before-use`; Guacamole fragt nur dieses Passwort ab. Nach der Guacamole-Anmeldung
   verlangen Desktop und Shell getrennt die Linux-Zugangsdaten. Das Linux-Passwort
   wird vom Builder nicht geändert; Rootrechte über `sudo`.
   Der Switch **SSH im Steuernetz aktivieren** ist standardmäßig ausgeschaltet.
   Bei Aktivierung verwendet normaler SSH den Linux-Zugang und bleibt auf das
   Steuernetz begrenzt. Die Guacamole-Shell benötigt diesen Switch nicht.
4. **Image erstellen**. Der Builder arbeitet auf einer Kopie und schreibt Image,
   Prüfsumme, Paketmanifest und Bauprotokoll in einen neuen Ordner unter `dist/`.
5. Erst ein vollständig erstelltes persönliches Image auf eine ausreichend große
   Karte flashen. Die vollständige Hardwareabnahme steht noch aus; Testimages mit Beispiel-MAC
   sind nicht für die Anmeldung eigener Handys bestimmt.

Mit angegebenem Paketordner prüft der Builder Basis-Prüfsumme, benötigte Paketmenge,
Architektur, Versionen und Datei-Prüfsummen. Die Installation verwendet ausschließlich
die lokalen Dateien, ohne Paketlisten neu abzurufen. Bei fehlenden oder beschädigten
Dateien erscheint ein Fehler; es wird nicht heimlich nachgeladen. Ohne Pfad bleibt
der bisherige Download beim Imagebau aktiv. Installation, Entpacken und Komprimieren
bleiben bei beiden Varianten notwendig. Für eine andere Kali-Basis oder später
ergänzte Module einen passenden neuen Paketordner herunterladen.

Technische Grundlage sind APTs
[Download- und Offline-Installationsoptionen](https://manpages.debian.org/trixie/apt/apt-get.8.en.html).
Der Builder löst Paketabhängigkeiten nicht selbst auf.

Für den aktuellen Bau sind mindestens 32-GB-Karten vorgesehen. Das Image ist rund
17,5 GB groß, vor Kompression; auf dem Baucomputer zusätzlich Platz für Basisimage,
Arbeitskopie und Ergebnis freihalten. Auf diesem Laptop wird die WSL-Platte auf C:
gespeichert und verbraucht dort ebenfalls Speicher.

Das Steuernetz verwendet das interne Broadcom-WLAN als `ctrl0`, Deutschland,
Kanal 6, `10.78.0.1/24` und DHCP-Adressen `.20` bis `.99`. Der lokale Name `pi4`
führt zur Guacamole-Oberfläche. Das Steuernetz bietet keinen Internetzugang;
eine entsprechende Handy-Meldung ist deshalb erwartbar. Eine feste private WLAN-MAC ist möglich; eine bei
jeder Verbindung wechselnde MAC passt nicht zur hinterlegten Gerätezuordnung.

Passwörter werden nicht als persönliche Konfigurationsdatei gespeichert. Das
Image enthält die nötigen gerätebezogenen WPA-Schlüssel und ist daher privat zu
behandeln. Es gibt keinen allgemeinen WLAN-Ersatzschlüssel.

## Vereinbarter Ablauf

Offizielles Kali-Image auswählen → Steuergeräte und Zugangsdaten eintragen →
lokal angepasstes Image erzeugen → flashen → Steuernetz verbinden →
Im Steuer-WLAN das Zertifikat unter `http://pi4/cert` herunterladen und
auf dem Steuergerät als vertrauenswürdig einrichten. Anschließend
`https://pi4/` öffnen und Desktop oder Shell auswählen. Der Zertifikatsdownload
ist auch unter `http://10.78.0.1/cert` erreichbar. Das öffentliche
Zertifikat liegt zusätzlich als `pi4-ca.crt` im Image-Ausgabeordner.

Die Sichtbarkeit wird später mit `wifi visible` und `wifi invisible` umgeschaltet.
Sie ist kein Eingabefeld im Imagebuilder. Ein frisch eingerichtetes System startet sichtbar.

## Hardware und Bauumgebung

| Bestandteil | Zweck / erforderlicher Nachweis |
| --- | --- |
| Raspberry Pi 4 mit internem WLAN | Kali ARM64 und Steuernetz; RAM des tatsächlich verwendeten Pi dokumentieren |
| ALFA AWUS036ACM | Externes Arbeits-WLAN; vorhandener Adapter mit MT7612U / mt76x2u |
| microSD und Kartenleser | Kapazität für das konkrete Kali-Image, Ergänzungen und Arbeitsdaten prüfen |
| Geeignetes Pi-Netzteil und Kühlung | Stabilität mit Desktoplast und angeschlossenem USB-Adapter prüfen |
| Windows-Laptop mit Linux-Bauumgebung | Lokaler Builder; Windows/WSL2-Bau geprüft, native Linux-Desktop-Abnahme noch offen |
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

## Gestaltung und Symbolquellen

Banner vom Benutzer bereitgestellt. Die Lucide-Symbole `eye` und `eye-off` wurden
aus der bisherigen lokalen Builder-Vorlage übernommen; `folder-open`, `plus` und `minus`
stammen aus dem [offiziellen Lucide-Repository](https://github.com/lucide-icons/lucide/tree/main/icons),
abgerufen am 17./18.10.2026. Lizenz: [builder/assets/icons/LICENSE](builder/assets/icons/LICENSE).
Alle Dateien liegen lokal; keine CDN-Abhängigkeit zur Laufzeit.
