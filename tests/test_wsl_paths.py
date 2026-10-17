import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from builder.web import linux_path


@unittest.skipUnless(os.name == "nt", "Windows/WSL integration")
class WslPathTests(unittest.TestCase):
    def test_real_path_with_spaces_and_shell_metacharacters(self):
        with tempfile.TemporaryDirectory(prefix="Pi4 Pfad & ") as folder:
            path = Path(folder) / "ä $test ' Datei.txt"
            path.write_text("path-test")
            mapped = linux_path(path)
            result = subprocess.run(["wsl.exe", "-d", "Ubuntu-24.04", "--exec", "cat", mapped],
                                    capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, repr(mapped) + ": " + result.stderr)
            self.assertEqual(result.stdout, "path-test")


if __name__ == "__main__":
    unittest.main()
