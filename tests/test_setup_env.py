"""Setup guards must leave existing environments and incomplete checkouts untouched."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class SetupEnvTest(unittest.TestCase):
    def test_existing_environment_is_never_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "scripts").mkdir()
            script = root / "scripts/setup_env.sh"
            shutil.copy2(Path(__file__).resolve().parents[1] / "scripts/setup_env.sh", script)
            environment = root / "existing-env"
            environment.mkdir()
            marker = environment / "important"
            marker.write_text("keep")
            result = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                                    env={**os.environ, "JEVDUO_ENV": str(environment)}, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn("环境已存在", result.stderr)
            self.assertEqual(marker.read_text(), "keep")
            self.assertFalse((root / ".venv").exists())
