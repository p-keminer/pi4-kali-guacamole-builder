"""Render standard Linux configuration. No custom runtime network daemon."""
from hashlib import pbkdf2_hmac
import os
from pathlib import Path
from .config import Configuration

CONTROL_IFACE = "ctrl0"
CONTROL_IP = "10.78.0.1"
CONTROL_HOST = "pi4"
COUNTRY = "DE"
CHANNEL = 6


def prepare_ssh_alias(root: Path) -> None:
    """Replace only the distro alias before separately masking both names."""
    alias = root / "etc/systemd/system/sshd.service"
    if alias.is_symlink():
        target = os.readlink(alias)
        if target == "/dev/null":
            return
        if target not in {"/usr/lib/systemd/system/ssh.service", "/lib/systemd/system/ssh.service", "ssh.service"}:
            raise RuntimeError("Unbekannter SSH-Dienstalias; keine Änderung.")
        alias.unlink()
    elif alias.exists():
        raise RuntimeError("Eigener sshd.service gefunden; keine Änderung.")


def prepare_base(root: Path) -> None:
    """Hand the pinned image's Ethernet DHCP profile to NetworkManager."""
    profile = root / "etc/network/interfaces.d/eth0"
    if profile.is_symlink():
        raise RuntimeError("Unerwartetes Ethernetprofil in der Kali-Basis.")
    if not profile.exists():
        return
    lines = [line.split("#", 1)[0].strip() for line in profile.read_text().splitlines()]
    if [line for line in lines if line] != ["auto eth0", "allow-hotplug eth0", "iface eth0 inet dhcp"]:
        raise RuntimeError("Unbekanntes Ethernetprofil; Kali-Basis vor der Änderung prüfen.")
    # ifupdown's auto and hotplug jobs otherwise contend for the same lock
    # without a cable. Removing only auto leaves hotplug and NM exclusion active.
    profile.unlink()


def prepare_unused_sslh_generator(root: Path) -> bool:
    """Keep the unused stock port multiplexer out of our separate SSH/TLS layout."""
    vendor = root / "usr/lib/systemd/system-generators/systemd-sslh-generator"
    if not vendor.exists():
        return False
    if vendor.is_symlink() or not vendor.is_file():
        raise RuntimeError("Unerwarteter sslh-Generator; keine Änderung.")
    configuration = root / "etc/sslh"
    legacy = root / "etc/sslh.cfg"
    if legacy.exists() or legacy.is_symlink() or configuration.is_symlink() or (
            configuration.exists() and (not configuration.is_dir() or any(configuration.iterdir()))):
        raise RuntimeError("Vorhandene sslh-Konfiguration; Portbelegung vor Imageänderung prüfen.")
    directory = root / "etc/systemd/system-generators"
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise RuntimeError("Unerwartetes Generatorverzeichnis; keine Änderung.")
    target = directory / "systemd-sslh-generator"
    if target.is_symlink():
        if os.readlink(target) == "/dev/null":
            return False
        raise RuntimeError("Eigener sslh-Generatoroverride; keine Änderung.")
    if target.exists():
        raise RuntimeError("Eigener sslh-Generatoroverride; keine Änderung.")
    directory.mkdir(mode=0o755, parents=True, exist_ok=True)
    target.symlink_to("/dev/null")
    return True


def render(config: Configuration) -> dict[str, tuple[int, str]]:
    psk = "".join(
        f"{d.mac} {pbkdf2_hmac('sha1', d.password.encode('ascii'), config.ssid.encode('utf-8'), 4096, 32).hex()}\n"
        for d in config.devices
    )
    web_rule = '    iifname "ctrl0" tcp dport { 80, 443 } accept\n' if config.remote else ''
    ssh_rule = '    iifname "ctrl0" tcp dport 22 accept\n' if config.remote and config.remote.direct_ssh else ''
    files = {
        "etc/systemd/network/10-pi4-control.link": (0o644, """[Match]
Driver=brcmfmac

[Link]
Name=ctrl0
"""),
        "etc/NetworkManager/conf.d/90-pi4-control.conf": (0o644, """[device-pi4-control]
match-device=interface-name:ctrl0;driver:brcmfmac
managed=0
"""),
        "etc/cloud/cloud.cfg.d/90-pi4-network.cfg": (0o644, """# Network ownership is configured by the image builder.
network:
  config: disabled
disable_network_activation: true
"""),
        "etc/systemd/network/20-pi4-control.network": (0o644, f"""[Match]
Name={CONTROL_IFACE}

[Link]
RequiredForOnline=no

[Network]
Address={CONTROL_IP}/24
DHCP=no
LinkLocalAddressing=no
IPv6AcceptRA=no
ConfigureWithoutCarrier=yes
"""),
        "etc/hostapd/hostapd.conf": (0o600, f"""interface={CONTROL_IFACE}
driver=nl80211
ssid2={config.ssid.encode('utf-8').hex()}
country_code={COUNTRY}
ieee80211d=1
hw_mode=g
channel={CHANNEL}
wmm_enabled=1
ieee80211n=1
auth_algs=1
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_psk_file=/etc/hostapd/pi4.psk
macaddr_acl=1
accept_mac_file=/etc/hostapd/pi4.accept
ignore_broadcast_ssid=0
wps_state=0
ctrl_interface=/run/hostapd
"""),
        "etc/hostapd/pi4.psk": (0o600, psk),
        "etc/hostapd/pi4.accept": (0o600, "".join(d.mac + "\n" for d in config.devices)),
        "etc/systemd/system/hostapd.service.d/pi4.conf": (0o644, """[Unit]
Requires=systemd-networkd.service
After=systemd-networkd.service sys-subsystem-net-devices-ctrl0.device
BindsTo=sys-subsystem-net-devices-ctrl0.device

[Service]
Restart=on-failure
RestartSec=2
"""),
        "etc/dnsmasq.d/pi4-control.conf": (0o644, f"""# Local control network and hostname; no upstream DNS or internet forwarding.
interface={CONTROL_IFACE}
except-interface=lo
bind-dynamic
no-resolv
no-hosts
local=/{CONTROL_HOST}/
host-record={CONTROL_HOST},{CONTROL_IP}
dhcp-range=10.78.0.20,10.78.0.99,255.255.255.0,12h
dhcp-option=3,{CONTROL_IP}
dhcp-option=6,{CONTROL_IP}
dhcp-authoritative
"""),
        "etc/systemd/system/dnsmasq.service.d/pi4.conf": (0o644, """[Unit]
# Local DHCP must not wait for an internet connection or a first WLAN client.
Requires=
Requires=systemd-networkd.service
After=
After=systemd-networkd.service
Wants=
Before=

[Service]
# Control clients only: do not replace the Pi's system DNS resolver.
ExecStartPost=
ExecStop=
"""),
        "etc/sysctl.d/90-pi4-control.conf": (0o644, """net.ipv4.ip_forward=0
net.ipv6.conf.all.forwarding=0
"""),
        "etc/nftables.conf": (0o600, """#!/usr/sbin/nft -f
flush ruleset
table inet pi4 {
  chain input {
    type filter hook input priority filter; policy drop;
    iifname "lo" accept
    ct state established,related accept
    iifname "ctrl0" udp sport 68 udp dport 67 accept
    iifname "ctrl0" udp dport 53 accept
    iifname "ctrl0" tcp dport 53 accept
    iifname "ctrl0" ip protocol icmp accept
  }
  chain forward {
    type filter hook forward priority filter; policy drop;
  }
  chain output {
    type filter hook output priority filter; policy accept;
  }
}
"""),
        "etc/systemd/system/pi4-radio.service": (0o644, """[Unit]
Description=Enable Pi 4 internal Wi-Fi
Before=hostapd.service

[Service]
Type=oneshot
ExecStart=/usr/sbin/rfkill unblock wlan
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
"""),
    }
    path = "etc/nftables.conf"
    mode, firewall = files[path]
    files[path] = (mode, firewall.replace('    iifname "ctrl0" ip protocol icmp accept\n',
                                        '    iifname "ctrl0" ip protocol icmp accept\n' + web_rule + ssh_rule))
    return files
