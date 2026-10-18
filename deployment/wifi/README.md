# WLAN-Treiberkorrektur

Das offizielle Kali-Paket `brcmfmac-nexmon-dkms` 6.12.2 enthält den Fehler beim
Versand von Action Frames durch einen allein von hostapd verwalteten Zugangspunkt.
Der Builder wendet ausschließlich den Linux-Upstreamfix
[3776c685ebe5](https://github.com/torvalds/linux/commit/3776c685ebe5f43e9060af06872661de55e80b9a)
an und erstellt daraus lokal `6.12.2+pi4.1`.

Quelle: [offizielles Kali-DEB](https://kali.download/kali/pool/contrib/b/brcmfmac-nexmon-dkms/brcmfmac-nexmon-dkms_6.12.2_all.deb).
SHA256: `e84b68fe35f8c065e0e9513f5a0f542236204c0c9ab6db7a32540988b22262ae`.
Der Pin wurde am 18.10.2026 mit dem signaturgeprüften Kali-Paketindex abgeglichen.
Der gemeinsame Paketdownload/-cache des Builders stellt die Datei bereit.

Die Änderung umfasst `cfg80211.c`, `p2p.c` und `p2p.h`; nur der Patchkontext wurde
an Kali 6.12.2 angepasst. Geänderte Quellzeilen sind identisch zum Upstreamfix.
Quellhashes vor/nach Anwendung, Anwendung ohne Fuzz sowie Paketversion und der
installierte Pi-4-Kerneltreiber werden geprüft. Kein laufendes Modul wird entladen.

Urheber des Fixes: Gokul Sivakumar / Infineon; Upstream-Signaturen und Herkunft
stehen im Patch. Die vorhandenen ISC-Lizenz- und Broadcom-Urheberhinweise der drei
geänderten Treiberquellen sowie die
Copyrightdatei des Kali-Pakets bleiben vollständig erhalten. Das lokale Paket
kennzeichnet seinen Maintainer separat und erhält die originale Maintainerangabe.

Bei einer neuen Kali-Basis müssen Paketpin, Quellhashes und Kernelprüfung bewusst
neu geprüft werden; unbekannte Versionen werden nicht stillschweigend gepatcht.
Der ursprüngliche Paketstand lässt sich mit dem offiziellen 6.12.2-DEB wieder
installieren; dieser enthält jedoch weiterhin den beschriebenen Fehler.
