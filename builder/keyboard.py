"""Use the standard Debian keyboard configuration and console cache."""
from pathlib import Path

from .config import ConfigError


def install(build, layout):
    """Set the image's keyboard; never load a keymap on the build host."""
    if layout not in ("de", "us"):
        raise ConfigError("Tastaturlayout muss de oder us sein.")
    root = Path(build.root).resolve()
    if root == Path("/") or not (root / "etc/os-release").is_file():
        raise ValueError("Tastaturkonfiguration benötigt die eingehängte Kali-Imagekopie.")
    build.write("etc/default/keyboard", f'''# Managed by the Pi4 image builder.
XKBMODEL="pc105"
XKBLAYOUT="{layout}"
XKBVARIANT=""
XKBOPTIONS=""
BACKSPACE="guess"
''', 0o644)
    # --save-only builds the standard boot cache without touching /dev/console.
    build.chroot("setupcon", "--keyboard-only", "--save-only")
