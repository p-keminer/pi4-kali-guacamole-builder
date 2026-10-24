import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    from builder import file_picker
except ImportError:
    file_picker = None


@unittest.skipIf(file_picker is None, "Tkinter is required for the native picker")
class PickerLanguageTests(unittest.TestCase):
    def test_translated_titles_keep_native_selection_options(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "Kali Ä.img.xz"
            image.touch()
            for language, image_title, folder_title in (
                ("de", "Kali-Image auswählen", "Paketordner auswählen"),
                ("en", "Select Kali image", "Select package folder"),
            ):
                for kind in ("image", "packages", "components"):
                    with self.subTest(language=language, kind=kind):
                        initial = image if kind == "image" else image.parent
                        options = {"language": language, "kind": kind, "initial": str(initial)}
                        with patch.object(file_picker.tk, "Tk") as root, \
                                patch.object(file_picker.filedialog, "askopenfilename", return_value=str(image)) as pick_image, \
                                patch.object(file_picker.filedialog, "askdirectory", return_value=temporary) as pick_folder, \
                                patch("sys.stdin", io.StringIO(json.dumps(options))), \
                                patch("sys.stdout", new_callable=io.StringIO) as output:
                            file_picker.main()
                            root.return_value.destroy.assert_called_once()
                            self.assertEqual(json.loads(output.getvalue()), str(initial))
                            if kind == "image":
                                self.assertEqual(pick_image.call_args.kwargs["title"], image_title)
                                self.assertEqual(pick_image.call_args.kwargs["initialfile"], image.name)
                                self.assertEqual(pick_image.call_args.kwargs["filetypes"][0][1], "*.img.xz")
                                pick_folder.assert_not_called()
                            else:
                                expected_title = ("Select component folder" if language == "en" else "Komponentenordner auswählen") if kind == "components" else folder_title
                                self.assertEqual(pick_folder.call_args.kwargs["title"], expected_title)
                                self.assertTrue(pick_folder.call_args.kwargs["mustexist"])
                                pick_image.assert_not_called()


if __name__ == "__main__":
    unittest.main()
