"""Native local file selection; the multi-gigabyte image is never uploaded."""
import json
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog


def main():
    options = json.load(sys.stdin)
    language = options.get("language", "de")
    if language not in ("de", "en"):
        raise ValueError("Ungültige Sprache.")
    english = language == "en"
    initial = Path(options["initial"]).expanduser()
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if options["kind"] in ("packages", "components"):
            component_folder = options["kind"] == "components"
            title = ("Select component folder" if english else "Komponentenordner auswählen") if component_folder else ("Select package folder" if english else "Paketordner auswählen")
            selected = filedialog.askdirectory(parent=root, title=title,
                                               initialdir=str(initial) if initial.is_dir() else None,
                                               mustexist=True)
        else:
            selected = filedialog.askopenfilename(
                parent=root, title="Select Kali image" if english else "Kali-Image auswählen",
                initialdir=str(initial.parent) if initial.parent.is_dir() else None,
                initialfile=initial.name if initial.is_file() else None,
                filetypes=[("Kali image" if english else "Kali-Image", "*.img.xz")],
            )
        # JSON escapes non-ASCII paths so Windows console encoding cannot corrupt them.
        print(json.dumps(selected), flush=True)
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
