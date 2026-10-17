"""Small shared input contract; no secrets in validation errors."""
from dataclasses import dataclass, field
import re


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Device:
    name: str
    mac: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class Configuration:
    ssid: str
    devices: tuple[Device, ...]


def validate(data: dict) -> Configuration:
    if not isinstance(data, dict) or set(data) != {"ssid", "devices"}:
        raise ConfigError("WLAN-Name und Steuergeräte angeben.")
    ssid = data["ssid"]
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode("utf-8")) <= 32:
        raise ConfigError("Der WLAN-Name muss 1 bis 32 UTF-8-Bytes lang sein.")
    if any(ord(c) < 32 or ord(c) == 127 for c in ssid):
        raise ConfigError("Der WLAN-Name darf keine Steuerzeichen enthalten.")
    rows = data["devices"]
    if not isinstance(rows, list) or not rows:
        raise ConfigError("Mindestens ein Steuergerät eintragen.")
    devices, macs = [], set()
    for index, row in enumerate(rows, 1):
        prefix = f"Steuergerät {index}: "
        if not isinstance(row, dict) or set(row) != {"name", "mac", "password"}:
            raise ConfigError(prefix + "Name, WLAN-MAC und WLAN-Passwort angeben.")
        name, mac, password = row["name"], row["mac"], row["password"]
        if not isinstance(name, str) or not name.strip() or any(ord(c) < 32 for c in name):
            raise ConfigError(prefix + "eine Bezeichnung ohne Zeilenumbrüche angeben.")
        if not isinstance(mac, str):
            raise ConfigError(prefix + "gültige WLAN-MAC angeben.")
        mac = mac.strip().lower().replace("-", ":")
        if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            raise ConfigError(prefix + "WLAN-MAC im Format AA:BB:CC:DD:EE:FF angeben.")
        if mac == "00:00:00:00:00:00" or int(mac[:2], 16) & 1:
            raise ConfigError(prefix + "eine Geräteadresse statt einer Gruppenadresse angeben.")
        if mac in macs:
            raise ConfigError(prefix + "diese WLAN-MAC wurde bereits eingetragen.")
        if not isinstance(password, str) or not 8 <= len(password) <= 63:
            raise ConfigError(prefix + "WPA2 benötigt ein WLAN-Passwort mit 8 bis 63 Zeichen.")
        if any(not 32 <= ord(c) <= 126 for c in password):
            raise ConfigError(prefix + "für WPA2 druckbare ASCII-Zeichen verwenden.")
        macs.add(mac)
        devices.append(Device(name.strip(), mac, password))
    return Configuration(ssid, tuple(devices))
