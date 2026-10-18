"""Use the standard Debian keyboard configuration and console cache."""
from pathlib import Path
import re
import stat

from .config import ConfigError


def install(build, layout):
    """Set the image's keyboard; never load a keymap on the build host."""
    if layout not in ("de", "us"):
        raise ConfigError("Tastaturlayout muss de oder us sein.")
    root = Path(build.root).resolve()
    if root == Path("/") or not (root / "etc/os-release").is_file():
        raise ValueError("Tastaturkonfiguration benötigt die eingehängte Kali-Imagekopie.")
    # The pinned Kali ARM image also sets XKB in cloud-init's first-boot runcmd.
    # Keep that standard initialization, but use the same selected layout so it
    # cannot silently restore US after our console/XFCE configuration.
    cloud = root / "etc/cloud/cloud.cfg"
    contents = cloud.read_text(encoding="utf-8")
    updated, count = re.subn(r'^  - localectl set-x11-keymap "(?:us|de)" pc105$',
                            f'  - localectl set-x11-keymap "{layout}" pc105',
                            contents, flags=re.MULTILINE)
    if count != 1 or contents.count("set-x11-keymap") != 1:
        raise ValueError("Unbekannte Kali-Erststart-Tastaturkonfiguration; Basisimage prüfen.")
    build.write("etc/cloud/cloud.cfg", updated, stat.S_IMODE(cloud.stat().st_mode))
    build.write("etc/default/keyboard", f'''# Managed by the Pi4 image builder.
XKBMODEL="pc105"
XKBLAYOUT="{layout}"
XKBVARIANT=""
XKBOPTIONS=""
BACKSPACE="guess"
''', 0o644)
    # --save-only builds the standard boot cache without touching /dev/console.
    build.chroot("setupcon", "--keyboard-only", "--save-only")
