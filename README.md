<a id="top"></a>

<div align="center">

[![Deutsch](https://img.shields.io/badge/🇩🇪_Deutsch-24292f?style=for-the-badge)](#deutsch)
[![English](https://img.shields.io/badge/🇬🇧_English-24292f?style=for-the-badge)](#english)

</div>



<a id="deutsch"></a>

# Pi4-Kali-Guacamole-Builder

Lokaler Imagebuilder für einen Raspberry Pi 4 mit Kali Linux ARM64, eigenem
Steuer-WLAN und browserbasiertem Zugriff auf XFCE-Desktop und unabhängige Shells.
Das persönliche Image entsteht auf dem eigenen Rechner; Kali-Images werden
über die offizielle Quelle bezogen.

<div align="center">

[![Übersicht](https://img.shields.io/badge/%C3%9Cbersicht-24292f?style=for-the-badge)](#de-uebersicht)
[![Funktionen](https://img.shields.io/badge/Funktionen-24292f?style=for-the-badge)](#de-funktionen)
[![Start](https://img.shields.io/badge/Start-24292f?style=for-the-badge)](#de-start)
[![Bedienung](https://img.shields.io/badge/Bedienung-24292f?style=for-the-badge)](#de-bedienung)
[![Tests](https://img.shields.io/badge/Tests-24292f?style=for-the-badge)](#de-tests)
[![Grenzen](https://img.shields.io/badge/Grenzen-24292f?style=for-the-badge)](#de-grenzen)
[![Repository](https://img.shields.io/badge/Repository-24292f?style=for-the-badge)](#de-repository)
[![Lizenz](https://img.shields.io/badge/Lizenz-24292f?style=for-the-badge)](#de-lizenz)

</div>

<a id="de-uebersicht"></a>

## Übersicht

| Bereich | Umsetzung |
|---|---|
| Zielgerät | Raspberry Pi 4 mit internem WLAN, Kali Linux ARM64 |
| Basisimage | Kali 2026.2, Datei und SHA-256 festgelegt in [base-image.json](base-image.json) |
| Builder | Python und lokale DE/EN-Browseroberfläche auf `127.0.0.1` |
| Bauumgebung | Windows mit WSL2 / Ubuntu 24.04 oder Linux mit Rootrechten |
| Fernzugriff | Apache Guacamole, XFCE-Desktop und getrennte tmux-Shells über HTTPS |
| Automations | Zehn fest gebundene Komponenten; Lüfter als einzige optionale Ergänzung |
| Ergebnis | Persönliches `.img.xz`, Prüfsumme, Manifest, CA-Zertifikat und Bauprotokoll |
| Projektlizenz | [MIT](LICENSE), Fremdteile mit eigenen [Lizenzhinweisen](THIRD_PARTY_NOTICES.md) |

Das Steuer-WLAN funktioniert auch ohne Internetfreigabe. Ein externer
USB-WLAN-Adapter oder LAN kann später ausdrücklich als Internet-Ausgang
ausgewählt werden.

<a id="de-funktionen"></a>

## Funktionen

| Bereich | Inhalt |
|---|---|
| Imagebau | SHA-256-Prüfung des Basisimages, Bearbeitung einer Kopie, eigener Ausgabeordner je Bau |
| Einrichtung | Gerätename, WLAN-Name, Steuergeräte mit eigener MAC-/Passwortzuordnung, Guacamole-Passwort |
| Sprache | Deutsche oder englische Oberfläche; passendes deutsches bzw. US-Tastaturlayout im Image |
| Steuer-WLAN | Internes WLAN als `ctrl0`, Standardname `Pi4`, lokale Verwaltung unter `https://pi4/` |
| Sitzungen | Ein XFCE-Ferndesktop und unabhängige Shells; Wiederaufruf laufender Sitzungen |
| Direkter SSH-Zugang | Im Builder optional, standardmäßig aus; bei Aktivierung auf das Steuer-WLAN begrenzt |
| Internetfreigabe | Bewusst gewählter WLAN-/LAN-Ausgang für Pi und ausgewählte Clients, ohne automatischen Wechsel auf einen anderen Ausgang |
| Share-Wächter | Nachführung von DNS, Ausgangsadressen, Gateway und nutzbarem IPv6 am gewählten Ausgang |
| Tor | Optionaler Laufzeitmodus mit DNS-/IPv6-Schutzregeln, Status, Exitprüfung und zeitgesteuerter Rotationsanforderung |
| Zusatz-WLAN | Separater USB-AP mit Willkommensseite, Gastisolation und auswählbarer Internetfreigabe |
| WLAN-Profile | Bestehende Profile wiederverwenden; automatisches Verbinden nur nach ausdrücklicher Freigabe |
| Lüfter | Optionaler Pi-4-Case-Fan an BCM GPIO14, Automatik/Aus und einstellbare Temperaturschwellen |

Die Quellarchive und Versionen stehen in [components.lock.json](components.lock.json).
Bei jedem Bau werden zehn Komponenten automatisch übernommen; mit Lüfter sind es
elf. Ihre deutschen und englischen TXT-Hilfen erscheinen beim ersten Start auf
dem Kali-Desktop. Internetfreigabe, Tor und Zusatz-AP werden durch die Installation
nicht eingeschaltet.

Zusätzlich enthält die [deutsche Kali-Lern- und Nachschlagesammlung](cheatsheets/README.md)
140 ausführliche Werkzeugblätter mit 2.069 kommentierten Shellaufrufen, GUI-Abläufen,
Ausgabeinterpretation und Fehlerdiagnose. Suchindex, 89 Begriffsgruppen und
61 typische Fragen erleichtern den Einstieg. Neue Images legen die TXT-Dateien unter
`help/cheatsheets` ab, lesbar mit `less`, `more`, `grep` und `head`.
Die Sammlung installiert die beschriebenen Tools nicht automatisch.

<a id="de-start"></a>

## Schnellstart

### Voraussetzungen

- Raspberry Pi 4, geeignetes Netzteil und Kühlung; microSD ab 32 GB.
- Für Internet über WLAN ein externer USB-WLAN-Adapter; die Integration enthält
  Unterstützung für den ALFA AWUS036ACM. Ein Zusatz-AP benötigt einen weiteren
  geeigneten USB-WLAN-Adapter.
- Python 3; für den grafischen Dateidialog zusätzlich Tkinter.
- Unter Windows: Python-`py`-Starter und WSL2 mit einer Distribution namens
  `Ubuntu-24.04`.
- Ausreichend freier Speicher für entpackte Basis, Arbeitskopie, Pakete und
  komprimiertes Ergebnis. WSL belegt zusätzlich Platz auf seinem Windows-Laufwerk.
- Internet für fehlende Pakete und Laufzeitarchive. Ein exakt passender, geprüfter
  lokaler Cache wird automatisch wiederverwendet.

Linux-Bauwerkzeuge, unter Windows innerhalb von WSL installieren:

```bash
sudo apt update
sudo apt install python3 python3-tk qemu-user-static util-linux fdisk mount e2fsprogs dosfstools xz-utils dpkg patch openssl
sudo systemctl restart systemd-binfmt
```

Auf x86-64 muss `/proc/sys/fs/binfmt_misc/qemu-aarch64` anschließend
`enabled` und das Flag `F` zeigen. Die Imagebearbeitung benötigt Rootrechte;
der Desktop-Browser wird als normaler Benutzer geöffnet.

### Builder starten

```bash
git clone https://github.com/p-keminer/Pi4-Kali-Guacamole-Builder.git
cd Pi4-Kali-Guacamole-Builder
```

**Windows:** `Start-Builder.cmd` öffnen oder:

```powershell
py -3 -m builder.web
```

**Linux:** `./Start-Builder.sh` starten oder:

```bash
sudo python3 -m builder.web --no-browser
```

Die ausgegebene `http://127.0.0.1:…`-Adresse im Browser öffnen und das
Builder-Terminal während des Baus geöffnet lassen. Das Ordnersymbol öffnet
einen lokalen Dateidialog; die Imagedatei wird nicht im Browser hochgeladen.
Das Bauen selbst kann bis zu 120 min. dauern.

### Persönliches Image erstellen

1. Das in [base-image.json](base-image.json) festgelegte offizielle Kali-Image
   herunterladen und auswählen. Der Builder kontrolliert dessen Prüfsumme.
2. Optional den Lüfter einbinden. Standard: ab 60 °C ein, unter 50 °C aus.
   Einstellbar sind ganze Werte mit `20 ≤ Aus < Ein ≤ 80 °C`.
3. Gerätenamen, WLAN-Namen und eigene Steuergeräte eintragen. Der Gerätename
   ist vom WLAN-Namen getrennt; Standard ist `kali-pi4`. Für jedes Steuergerät
   die tatsächlich verwendete WLAN-MAC und ein eigenes WPA2-Passwort angeben.
   Bei privaten WLAN-Adressen muss die hinterlegte MAC stabil bleiben.
4. Ein eigenes Guacamole-Passwort setzen. Es ersetzt nicht das vorhandene
   Linux-Passwort. Direkten SSH-Zugang nur bei Bedarf einschalten.
5. **Image erstellen** wählen. Image, Prüfsumme, Manifest, CA-Zertifikat und
   Protokoll entstehen in einem neuen Ordner unter `dist/`.
6. Erst das vollständig erstellte Image mit einem geeigneten Imager auf die
   microSD schreiben und anschließend am Pi prüfen. Der Builder flasht nicht selbst.

Persönliche Images enthalten die für die Anmeldung benötigten Schlüssel und
Zugangskonfigurationen. Sie gehören nicht in ein öffentliches Repository.

<a id="de-bedienung"></a>

## Zugriff und Bedienung

Mit dem eingerichteten Steuer-WLAN verbinden. Ohne aktiviertes Share ist eine
Meldung „kein Internet“ erwartbar. Der Pi ist lokal unter `10.78.0.1` erreichbar.

Das öffentliche CA-Zertifikat über `http://pi4/cert` oder
`http://10.78.0.1/cert` beziehen und auf dem Steuergerät vertrauenswürdig
einrichten. Es liegt zusätzlich als `pi4-ca.crt` im Image-Ausgabeordner.
Danach `https://pi4/` öffnen, mit dem Guacamole-Passwort anmelden und
Desktop oder Shell wählen. Beide verlangen anschließend die Linux-Zugangsdaten.

Browser-Neuladen, Tab-Schließen und eine WLAN-Unterbrechung beenden die
Pi-Sitzungen nicht. Das X an einer Sitzung oder `exit` in ihrer Shell beendet
sie ausdrücklich. Ein Neustart oder Stromausfall beendet die laufenden Prozesse.

### Häufige Befehle auf dem Pi

```bash
auto wifi --status
sudo auto wifi --interface wlan1 "Mein WLAN"
sudo auto wifi --interface wlan1 "Mein WLAN" --autoconnect-on
sudo auto wifi --interface wlan1 "Mein WLAN" --autoconnect-off

sudo auto share --wifi --from ctrl0 --to wlan1
sudo auto share --status
sudo auto share --off

sudo auto tor --on --rotate-every 2m
sudo auto tor --status
sudo auto tor --check
sudo auto tor --rotation-off
sudo auto tor --off

sudo auto ap --invisible
sudo auto ap --visible

auto fan --status
sudo auto fan --auto
sudo auto fan --off
```

`auto fan` ist nur mit eingebundener Lüfterkomponente vorhanden. Für andere
Funktionen und die vollständige Syntax `auto --help` bzw. `auto <Befehl> --help`
und die mitgelieferten Desktop-Hilfen verwenden.

Bei `auto share` bezeichnet `--from` das Quellnetz und `--to` den gewählten
Internet-Ausgang. Die frühere Schreibweise `--interface` bleibt dort als
Kompatibilitätsalias erhalten; `auto wifi` verwendet weiterhin `--interface`.
Die Beispiele sind bewusst auszuführende Betriebsänderungen.

Der Share-Wächter folgt Änderungen am ausgewählten Ausgang; er wählt keinen
anderen Adapter als Ersatz. Ein realer Link- oder Quelladressverlust kann
Verbindungen unterbrechen. WLAN-Autoconnect ist eine getrennte Profilfreigabe:
Die Schalter verwenden ein bestehendes Profil samt Passwort weiter.

<a id="de-tests"></a>

## Tests

[GitHub Actions](.github/workflows/component-contract.yml) prüft auf einem
Linux-Runner sechs Gruppen: Archivverträge, die tatsächlich gebundenen
10/11-Komponentensätze, Konfiguration und Richtlinien, Browseroberfläche,
Paketlocks sowie den Imageworker-Lebenszyklus. Umfang, Voraussetzungen und
bewusste Prüfgrenzen stehen in [.github/CI.md](.github/CI.md).

Einzelne Python-Prüfungen lassen sich im Projektordner ausführen:

```bash
python3 -m unittest tests.test_config tests.test_config_network tests.test_hostname -v
```

Die gebundenen Komponenten lassen sich unter Linux/WSL in einem temporären
Dateibaum prüfen:

```bash
sudo python3 .github/scripts/check_bundled_components.py --output /tmp/pi4-builder-components.json
```

Dabei werden Installerbefehle aufgezeichnet; kein Kali-Image wird bearbeitet,
kein Paket installiert und kein Dienst gestartet. Ein grüner CI-Lauf ersetzt
keinen vollständigen ARM64-Imagebau, Erststart oder Hardwaretest.

<a id="de-grenzen"></a>

## Bekannte Grenzen

- Das Steuer-WLAN zu verbergen unterdrückt seinen Namen in Beacons; es macht
  den Funkverkehr nicht unsichtbar. Die automatische Wiederverbindung hängt
  auch vom Client ab und gelang in einer iPhone-Probe erst nach manueller Auswahl.
- Tor transportiert hier IPv4-TCP und unterstützte DNS-Anfragen. Anderer
  UDP- und externer Anwendungs-IPv6-Verkehr wird gesperrt. Eine
  Rotationsanforderung garantiert weder eine neue IP noch den Erfolg jedes
  einzelnen Versuchs; laufende Verbindungen werden nicht pauschal getrennt.
- Gezielte DNS-/Adress-/Uplinktests und je zwei Stunden Beobachtung im Normal-
  und Tor-Modus wurden durchgeführt. Dabei gab es vereinzelt Unterbrechungen und TLS-/DNS-
  Fehler. Somit keine lückenlose Wiedergabe-, Fehlerfreiheits-
  oder allgemeine Leakfreiheitszusage.
- Ein längerer Bootstillstand blieb in fünf anschließenden Neustarts
  unreproduziert.

<a id="de-repository"></a>

## Repository und lokale Daten

| Pfad | Inhalt |
|---|---|
| [builder/](builder/) | Python-Builder, lokale Browseroberfläche und Assets |
| [deployment/](deployment/) | Dienstvorlagen, Guacamole-Erweiterungen und verifizierte Quellpatches |
| [components/](components/) | Aktuell gebundene Automations-Quellarchive mit eingebetteten Manifesten; [Lizenz](LICENSES/Automations-MIT.txt) |
| [tests/](tests/) | Isolierte Python-, Browser- und Laufzeitverträge |
| [tools/](tools/) | Temporäre Komponenten-Assembly |
| [.github/](.github/) | Workflow, CI-Adapter und Prüfumfang |


Komponenten werden im getrennten
[Automations-Repository](https://github.com/p-keminer/Automations) gepflegt.
Neue Fassungen werden als geprüftes Quellarchiv zusammen mit ihrem Lock
übernommen; es gibt keinen automatischen Bezug von `latest`.

Weitere technische Hinweise: [Komponenten](components/README.md),

<a id="de-lizenz"></a>

## Lizenz und Herkunft

Eigener Buildercode, Vorlagen, Tests und originale Projektassets stehen unter
der [MIT-Lizenz](LICENSE). Fremdteile behalten ihre jeweiligen Lizenzen;
Dateiumfang, Herkunft und Lizenztexte stehen in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) und [LICENSES/](LICENSES/).

Dies ist ein unabhängiges Community-Projekt. Es ist kein offizielles Produkt
von OffSec/Kali Linux, Apache, Raspberry Pi oder Xfce und wird von diesen
Projekten nicht unterstützt oder herausgegeben.

<div align="center">

[![Nach oben](https://img.shields.io/badge/⬆_Nach_oben-24292f?style=for-the-badge)](#top)

</div>

---

<a id="english"></a>

# Pi4-Kali-Guacamole-Builder

Local image builder for a Raspberry Pi 4 running Kali Linux ARM64, with a
dedicated control Wi-Fi network and browser access to an XFCE desktop and
independent shells. Personal images are built on your own computer; the
Kali base image is obtained from its official source.

<div align="center">

[![Overview](https://img.shields.io/badge/Overview-24292f?style=for-the-badge)](#en-overview)
[![Features](https://img.shields.io/badge/Features-24292f?style=for-the-badge)](#en-features)
[![Start](https://img.shields.io/badge/Start-24292f?style=for-the-badge)](#en-start)
[![Usage](https://img.shields.io/badge/Usage-24292f?style=for-the-badge)](#en-usage)
[![Tests](https://img.shields.io/badge/Tests-24292f?style=for-the-badge)](#en-tests)
[![Limits](https://img.shields.io/badge/Limits-24292f?style=for-the-badge)](#en-limits)
[![Repository](https://img.shields.io/badge/Repository-24292f?style=for-the-badge)](#en-repository)
[![License](https://img.shields.io/badge/License-24292f?style=for-the-badge)](#en-license)

</div>

<a id="en-overview"></a>

## Overview

| Area | Implementation |
|---|---|
| Target | Raspberry Pi 4 with internal Wi-Fi, Kali Linux ARM64 |
| Base image | Kali 2026.2, filename and SHA-256 pinned in [base-image.json](base-image.json) |
| Builder | Python and a local German/English browser interface on `127.0.0.1` |
| Build environment | Windows with WSL2 / Ubuntu 24.04, or Linux with root privileges |
| Remote access | Apache Guacamole, an XFCE desktop and separate tmux shells over HTTPS |
| Automations | Ten pinned components; fan control is the only optional addition |
| Output | Personal `.img.xz`, checksum, manifest, CA certificate and build log |
| Project license | [MIT](LICENSE), with separate [third-party notices](THIRD_PARTY_NOTICES.md) |

The control Wi-Fi works without Internet sharing. An external USB Wi-Fi
adapter or Ethernet can later be explicitly selected as the Internet uplink.

<a id="en-features"></a>

## Features

| Area | Contents |
|---|---|
| Image build | Base-image SHA-256 verification, editing a copy, a separate output directory per build |
| Configuration | Hostname, Wi-Fi name, per-device MAC/password mapping and Guacamole password |
| Language | German or English interface; corresponding German or US keyboard layout in the image |
| Control Wi-Fi | Internal radio as `ctrl0`, default SSID `Pi4`, local administration at `https://pi4/` |
| Sessions | One remote XFCE desktop, independent shells and access to running sessions |
| Direct SSH | Optional and off by default; restricted to the control Wi-Fi when enabled |
| Internet sharing | Explicit Wi-Fi/Ethernet uplink for the Pi and selected clients, without automatic fallback to another uplink |
| Share watcher | Tracks DNS, uplink addresses, gateway and usable IPv6 on the selected interface |
| Tor | Optional runtime mode with DNS/IPv6 guards, status, exit verification and scheduled rotation requests |
| Guest Wi-Fi | Separate USB access point with a welcome page, guest isolation and selectable Internet sharing |
| Wi-Fi profiles | Reuses stored profiles; automatic connection requires explicit opt-in |
| Fan | Optional Pi 4 Case Fan on BCM GPIO14, automatic/off modes and configurable temperature thresholds |

[components.lock.json](components.lock.json) pins the source archives and
versions. Every build includes ten components, or eleven with fan control.
German and English TXT help files appear on the Kali desktop on first boot.
Installation does not enable sharing, Tor or the guest access point.

The [German Kali learning and reference collection](cheatsheets/README.md) adds
140 detailed tool sheets with 2,069 annotated shell commands, GUI workflows,
output interpretation and troubleshooting, plus 89 term groups and 61 common questions.
New images place these plain TXT files in `help/cheatsheets` on the desktop,
ready for `less`, `more`, `grep` and `head`. The reference does not install
the tools it describes.

<a id="en-start"></a>

## Getting started

### Requirements

- Raspberry Pi 4, suitable power supply and cooling; a microSD card of at least 32 GB.
- An external USB Wi-Fi adapter for a wireless uplink; the integration includes
  support for the ALFA AWUS036ACM. A guest AP needs another suitable USB Wi-Fi adapter.
- Python 3; Tkinter for the graphical file picker.
- On Windows: the Python `py` launcher and WSL2 with a distribution named
  `Ubuntu-24.04`.
- Free space for the extracted base, working copy, packages and compressed output.
  WSL also occupies space on its Windows host drive.
- Internet for missing packages and runtime archives. An exactly matching,
  verified local cache is reused automatically.

Install the Linux build tools inside WSL when using Windows:

```bash
sudo apt update
sudo apt install python3 python3-tk qemu-user-static util-linux fdisk mount e2fsprogs dosfstools xz-utils dpkg patch openssl
sudo systemctl restart systemd-binfmt
```

On x86-64, `/proc/sys/fs/binfmt_misc/qemu-aarch64` must show `enabled`
and the `F` flag. Editing the image requires root privileges; open the
desktop browser as a normal user.

### Start the builder

```bash
git clone https://github.com/p-keminer/Pi4-Kali-Guacamole-Builder.git
cd Pi4-Kali-Guacamole-Builder
```

**Windows:** open `Start-Builder.cmd`, or run:

```powershell
py -3 -m builder.web
```

**Linux:** run `./Start-Builder.sh`, or:

```bash
sudo python3 -m builder.web --no-browser
```

Open the printed `http://127.0.0.1:…` address and leave the builder terminal
open during the build. The folder icon opens a local file picker; the image
is not uploaded through the browser.
The construction itself can take up to 120 minutes.

### Build a personal image

1. Download and select the official Kali image pinned in
   [base-image.json](base-image.json). The builder verifies its checksum.
2. Optionally include fan control. Defaults: on at 60 °C, off below 50 °C.
   Thresholds are integers satisfying `20 ≤ off < on ≤ 80 °C`.
3. Set the hostname, Wi-Fi name and your control devices. The hostname is
   separate from the Wi-Fi SSID and defaults to `kali-pi4`. Enter each device's
   actual Wi-Fi MAC and its own WPA2 password. Private Wi-Fi addresses must
   remain stable for the configured mapping.
4. Set your own Guacamole password. It does not replace the existing Linux
   password. Enable direct SSH only if needed.
5. Choose **Create image**. The image, checksum, manifest, CA certificate and
   log are written to a new directory under `dist/`.
6. Write only the completed image to microSD using an appropriate imager,
   then test it on the Pi. The builder does not flash a card.

Personal images contain the keys and configuration required for access.
Keep them out of public repositories.

<a id="en-usage"></a>

## Access and usage

Connect to the configured control Wi-Fi. A “no Internet” message is expected
while sharing is off. The Pi's local address is `10.78.0.1`.

Download the public CA certificate from `http://pi4/cert` or
`http://10.78.0.1/cert` and configure trust on your control device. A copy,
`pi4-ca.crt`, is also included in the image output directory. Open
`https://pi4/`, enter the Guacamole password, then choose Desktop or Shell.
Both subsequently ask for the Linux credentials.

Reloading, closing a tab or losing Wi-Fi does not terminate the Pi sessions.
The X on a session or `exit` inside its shell explicitly ends it.
Rebooting or powering off the Pi terminates the running processes.

### Common commands on the Pi

```bash
auto wifi --status
sudo auto wifi --interface wlan1 "My Wi-Fi"
sudo auto wifi --interface wlan1 "My Wi-Fi" --autoconnect-on
sudo auto wifi --interface wlan1 "My Wi-Fi" --autoconnect-off

sudo auto share --wifi --from ctrl0 --to wlan1
sudo auto share --status
sudo auto share --off

sudo auto tor --on --rotate-every 2m
sudo auto tor --status
sudo auto tor --check
sudo auto tor --rotation-off
sudo auto tor --off

sudo auto ap --invisible
sudo auto ap --visible

auto fan --status
sudo auto fan --auto
sudo auto fan --off
```

`auto fan` exists only when fan control is included. Use `auto --help`,
`auto <command> --help` and the installed desktop help for the complete syntax.

For `auto share`, `--from` selects the source network and `--to` selects the
Internet uplink. The previous `--interface` spelling remains a compatibility
alias there; `auto wifi` still uses `--interface`. The examples intentionally
change runtime state when executed.

The Share watcher follows changes on the selected uplink and does not select
another adapter as a fallback. Actual link or source-address loss may interrupt
connections. Wi-Fi autoconnect is a separate profile permission: its switches
reuse the existing profile and password.

<a id="en-tests"></a>

## Tests

[GitHub Actions](.github/workflows/component-contract.yml) checks six groups
on a Linux runner: archive contracts, the actual pinned 10/11-component sets,
configuration and policies, browser UI, package locks and image-worker lifecycle.
See [.github/CI.md](.github/CI.md) for scope, requirements and limits.

Run individual Python checks from the project directory:

```bash
python3 -m unittest tests.test_config tests.test_config_network tests.test_hostname -v
```

Assemble the pinned components in a temporary filesystem on Linux/WSL:

```bash
sudo python3 .github/scripts/check_bundled_components.py --output /tmp/pi4-builder-components.json
```

Installer commands are recorded; no Kali image is edited, package installed
or service started. Passing CI does not replace a full ARM64 image build,
first boot or hardware tests.

<a id="en-limits"></a>

## Known limits

- Hiding the control Wi-Fi network suppresses its name in beacons; it does
  not make the radio traffic invisible. Automatic reconnection also depends
  on the client and, in a test with an iPhone, succeeded only after manual selection.
- Tor transports IPv4-TCP and supported DNS queries here. Other
  UDP and external application IPv6 traffic is blocked. A
  rotation request does not guarantee a new IP address or the success of every
  individual attempt; active connections are not disconnected across the board.
- Targeted DNS, address, and uplink tests, along with two hours each of monitoring in normal
  and Tor modes, were conducted. There were occasional interruptions and TLS/DNS
  errors. Therefore, no guarantee of seamless playback, error-free operation,
  or general leak-free performance is provided.
- A prolonged boot failure was not reproduced in five subsequent reboots

<a id="en-repository"></a>

## Repository and local data

| Path | Contents |
|---|---|
| [builder/](builder/) | Python builder, local browser interface and assets |
| [deployment/](deployment/) | Service templates, Guacamole extensions and verified source patches |
| [components/](components/) | Currently pinned Automations source archives with embedded manifests; [license](LICENSES/Automations-MIT.txt) |
| [tests/](tests/) | Isolated Python, browser and runtime contracts |
| [tools/](tools/) | Temporary component assembly |
| [.github/](.github/) | Workflow, CI adapter and test scope |


Components are maintained in the separate
[Automations repository](https://github.com/p-keminer/Automations).
Updates pair a reviewed source archive with its lock; no automatic
`latest` download is used.

Further technical notes: [Components](components/README.md),

<a id="en-license"></a>

## License and provenance

Original builder code, templates, tests and project assets use the
[MIT license](LICENSE). Third-party material retains its own licenses;
file scopes, provenance and license texts are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSES/](LICENSES/).

This is an independent community project, not an official product of,
affiliated with or endorsed by OffSec/Kali Linux, Apache, Raspberry Pi or Xfce.

<div align="center">

[![Back to top](https://img.shields.io/badge/⬆_Back_to_top-24292f?style=for-the-badge)](#top)

</div>
