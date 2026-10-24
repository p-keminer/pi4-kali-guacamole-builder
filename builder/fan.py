"""Configure the optional Pi4 GPIO14 kernel fan on the mounted image copy."""
from pathlib import Path
import os
import re

from .config import validate_fan

SERVICE = "automations-fan-off.service"
BEGIN = "# BEGIN pi4-builder fan-control"
END = "# END pi4-builder fan-control"
MAX_CONFIG = 131072
BASE_OVERLAYS = {"vc4-kms-v3d", "dwc2,dr_mode=host"}
SERIAL_CONSOLES = {"console=ttyS0,115200", "console=serial0,115200"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def summary(policy):
    return {"enabled": policy.enabled, "on_celsius": policy.on_celsius,
            "off_celsius": policy.off_celsius}


def block(policy):
    return (f"{BEGIN}\n[all]\n[pi4]\nenable_uart=0\n"
            f"dtoverlay=gpio-fan,gpiopin=14,temp={policy.on_celsius * 1000},"
            f"hyst={(policy.on_celsius - policy.off_celsius) * 1000}\n[all]\n{END}\n")


def configure_boot(config, cmdline, policy):
    """Reject unowned GPIO/UART configuration; preserve unrelated base settings."""
    validate_fan(summary(policy))
    require("\0" not in config and "\0" not in cmdline, "Lüfter: ungültige Bootdatei.")
    if BEGIN in config or END in config:
        require(config.count(BEGIN) == config.count(END) == 1,
                "Lüfter: mehrdeutiger eigener Bootkonfigurationsblock.")
        pattern = re.escape(BEGIN) + (r"\n\[all\]\n\[pi4\]\nenable_uart=0\n"
            r"dtoverlay=gpio-fan,gpiopin=14,temp=([0-9]+),hyst=([0-9]+)\n\[all\]\n") + re.escape(END) + r"\n?"
        match = re.search(pattern, config)
        require(match is not None, "Lüfter: eigener Bootkonfigurationsblock wurde verändert.")
        old_on, old_hyst = map(int, match.groups())
        require(old_on % 1000 == old_hyst % 1000 == 0, "Lüfter: ungültige vorhandene Temperaturschwellen.")
        validate_fan({"enabled": False, "on_celsius": old_on // 1000,
                      "off_celsius": (old_on - old_hyst) // 1000})
        config = config[:match.start()] + config[match.end():]
    for raw in config.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("["):
            require(line in {"[all]", "[pi4]", "[pi5]", "[cm4]", "[cm5]"},
                    "Lüfter: unbekannter Bootfilter; GPIO14-Zuordnung kann nicht geprüft werden.")
            continue
        require(not re.match(r"include(?:\s|=)", line, re.I), "Lüfter: eingebundene Bootkonfiguration zuerst prüfen.")
        key, separator, value = line.partition("=")
        require(separator, "Lüfter: unbekannte Bootkonfiguration.")
        key, value = key.strip().lower(), value.strip()
        if key == "dtoverlay":
            require(value in BASE_OVERLAYS, "Lüfter: vorhandenes GPIO-/UART-Overlay oder unbekannte Pinbelegung.")
        elif key == "dtparam":
            require(value in {"audio=on", "audio=off"}, "Lüfter: vorhandene Hardwareparameter zuerst prüfen.")
        elif key == "enable_uart":
            require(value == "0", "Lüfter: GPIO14 wird für UART verwendet.")
        else:
            require(not any(part in key for part in ("gpio", "uart", "serial", "jtag"))
                    and key not in {"overlay_prefix", "os_prefix", "cmdline", "device_tree", "device_tree_address"},
                    "Lüfter: widersprüchliche Pin- oder Bootkonfiguration.")
    require(len(cmdline.splitlines()) == 1 and bool(cmdline.strip()), "Lüfter: Kernelparameter müssen in einer Zeile stehen.")
    tokens = cmdline.split()
    for token in tokens:
        if re.match(r"console=(?:serial[0-9]+|tty(?:S|AMA)[0-9]+)(?:,|$)", token):
            require(token in SERIAL_CONSOLES, "Lüfter: unbekannte serielle Konsole; Bootparameter zuerst prüfen.")
        require(not token.startswith(("earlycon", "kgdboc=", "kgdbwait")),
                "Lüfter: serielle Debug-Konfiguration zuerst prüfen.")
    filtered = [token for token in tokens if token not in SERIAL_CONSOLES]
    return config.rstrip() + "\n\n" + block(policy), " ".join(filtered) + "\n"


def require_image_path(root, path):
    require(path.is_relative_to(root), "Lüfter: Bootpfad liegt außerhalb der Imagekopie.")
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        require(not current.is_symlink(), "Lüfter: Symlink in der Image-Bootkonfiguration.")


def read_regular(root, path):
    require_image_path(root, path)
    require(path.is_file() and path.stat().st_size <= MAX_CONFIG, "Lüfter: benötigte Imagedatei fehlt oder ist zu groß.")
    with path.open("rb") as stream:
        data = stream.read(MAX_CONFIG + 1)
    require(len(data) <= MAX_CONFIG, "Lüfter: Imagedatei ist zu groß.")
    return data.decode("utf-8").replace("\r\n", "\n")


def persist_boot(boot, updated_config, updated_cmdline):
    """Persist both file data and the containing FAT directory metadata."""
    for name, content in (("config.txt", updated_config), ("cmdline.txt", updated_cmdline)):
        with (boot / name).open("wb") as stream:
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
    directory = os.open(boot, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def install(build, policy):
    if policy is None:
        return
    root = Path(build.root).resolve()
    boot = Path(build.boot) if build.boot is not None else None
    require(root != Path("/") and boot in (root / "boot", root / "boot/firmware"),
            "Lüfter: kein gültiger Boot-Mount der Imagekopie.")
    require((root / "etc/os-release").is_file(), "Lüfter: keine eingehängte Imagekopie.")
    config_path, cmdline_path = boot / "config.txt", boot / "cmdline.txt"
    config, cmdline = read_regular(root, config_path), read_regular(root, cmdline_path)
    # Require the selected component payload and native overlay before any edit.
    read_regular(root, root / "etc/systemd/system" / SERVICE)
    overlay = boot / "overlays/gpio-fan.dtbo"
    require_image_path(root, overlay)
    require(overlay.is_file() and not overlay.is_symlink(), "Lüfter: natives gpio-fan-Overlay fehlt.")
    updated_config, updated_cmdline = configure_boot(config, cmdline, policy)
    build.chroot("systemd-analyze", "verify", SERVICE)
    build.check_cancel()
    # FAT data and its directory entry must both reach the backing image before
    # the loop device is detached and the image is read for compression.
    persist_boot(boot, updated_config, updated_cmdline)
    build.chroot("systemctl", "disable" if policy.enabled else "enable", SERVICE)
