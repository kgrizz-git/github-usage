"""Tests for the temporary Pillow image-API guard script."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-pillow-image-usage"


def run_guard(source_dir: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run the guard script, optionally against a temporary source directory."""
    args = [str(SCRIPT)]
    if source_dir is not None:
        args.append(str(source_dir))
    return subprocess.run(args, cwd=ROOT, check=False, text=True, capture_output=True)


class PillowImageUsageGuardTests(unittest.TestCase):
    """Guard must detect Pillow APIs and fail closed."""

    def _run_source(self, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            return run_guard(root)

    def test_default_repository_source_is_clean(self) -> None:
        result = run_guard()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_clean_source_ignores_comments_and_strings(self) -> None:
        result = self._run_source(
            {
                "clean.py": '# from PIL import Image\nlabel = "ImageMath"\n',
                "nested/normal.py": "import os\nfrom pathlib import Path\n",
            }
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_detects_supported_pillow_import_forms(self) -> None:
        cases = {
            "from_pil.py": "from PIL import Image\n",
            "parenthesized.py": "from PIL import (\n    Image,\n)\n",
            "from_submodule.py": "from PIL.Image import Image as PILImage\n",
            "import_pil.py": "import PIL\n",
            "import_dotted.py": "import PIL.Image as I\n",
            "mixed_import.py": "import os, PIL.Image\n",
            "nested/deep_import.py": "import os, PIL.Image\n",
        }
        for filename, content in cases.items():
            with self.subTest(filename=filename):
                result = self._run_source({filename: content})
                self.assertEqual(result.returncode, 1)
                self.assertIn(filename, result.stderr)
                self.assertIn("imports", result.stderr)

    def test_detects_imagemath_references_and_image_calls(self) -> None:
        cases = {
            "imagemath_name.py": "value = ImageMath.lambda_eval(None)\n",
            "imagemath_attr.py": "value = pillow.ImageMath\n",
            "image_call.py": 'def render(pdf):\n    pdf.image("chart.png")\n',
        }
        for filename, content in cases.items():
            with self.subTest(filename=filename):
                result = self._run_source({filename: content})
                self.assertEqual(result.returncode, 1)
                self.assertIn(filename, result.stderr)

    def test_parse_errors_fail_closed(self) -> None:
        result = self._run_source({"broken.py": "def broken(\n"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("could not parse", result.stderr)

    def test_missing_source_directory_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_guard(Path(tmp) / "does-not-exist")
        self.assertEqual(result.returncode, 1)
        self.assertIn("source directory not found", result.stderr)
