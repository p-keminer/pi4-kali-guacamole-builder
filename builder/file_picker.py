"""Native local file selection; the multi-gigabyte image is never uploaded."""
import json
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog


def main():
    initial = Path(json.load(sys.stdin)).expanduser()
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        selected = filedialog.askopenfilename(
            parent=root, title="Kali-Image auswählen",
            initialdir=str(initial.parent) if initial.parent.is_dir() else None,
            initialfile=initial.name if initial.is_file() else None,
            filetypes=[("Kali-Image", "*.img.xz")],
        )
        # JSON escapes non-ASCII paths so Windows console encoding cannot corrupt them.
        print(json.dumps(selected), flush=True)
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
