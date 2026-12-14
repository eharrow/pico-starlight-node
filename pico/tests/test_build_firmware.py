import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


GENERATOR = Path(__file__).resolve().parents[1] / "build_firmware.py"
SOURCE = b"VALUE = 42\n\nif __name__ == '__main__':\n    print('firmware started')\n"


class FirmwareBuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "pico").mkdir()
        shutil.copyfile(GENERATOR, self.root / "pico" / "build_firmware.py")
        self.source = self.root / "pico" / "main.py"
        self.source.write_bytes(SOURCE)
        self.git("init", "--quiet")
        self.git("config", "user.name", "Firmware Test")
        self.git("config", "user.email", "firmware-test@example.invalid")
        self.git("add", "pico/main.py")
        self.git("commit", "--quiet", "-m", "firmware")
        self.commit = self.git("rev-parse", "HEAD").stdout.strip()

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, text=True, capture_output=True, check=True
        )

    def generate(self, directory="out"):
        output_dir = self.root / directory
        output_dir.mkdir(exist_ok=True)
        output = output_dir / "main.py"
        result = subprocess.run(
            [sys.executable, str(self.root / "pico" / "build_firmware.py"), str(output)],
            cwd=self.root, text=True, capture_output=True,
        )
        return result, output

    def assert_metadata(self, result, output, source, dirty):
        self.assertEqual(result.returncode, 0, result.stderr)
        identifier = (
            f"commit={self.commit} source_dirty={dirty} "
            f"source_sha256={hashlib.sha256(source).hexdigest()}"
        )
        self.assertIn(identifier, result.stdout)
        self.assertIn(f"# Firmware build: {identifier}", output.read_text())
        run = subprocess.run([sys.executable, str(output)], text=True, capture_output=True, check=True)
        self.assertEqual(run.stdout.splitlines(), [f"Firmware build: {identifier}", "firmware started"])
        return output.read_bytes()

    def test_clean_build_is_deterministic_and_ignores_unrelated_changes(self):
        (self.root / "other.txt").write_text("unrelated")
        result, output = self.generate()
        first = self.assert_metadata(result, output, SOURCE, "no")
        result, output = self.generate("second")
        self.assertEqual(first, self.assert_metadata(result, output, SOURCE, "no"))
        self.assertEqual(self.source.read_bytes(), SOURCE)

    def test_unstaged_source_change(self):
        changed = SOURCE + b"# local change\n"
        self.source.write_bytes(changed)
        result, output = self.generate()
        self.assert_metadata(result, output, changed, "yes")

    def test_staged_change_even_when_worktree_matches_head(self):
        self.source.write_bytes(SOURCE + b"# staged change\n")
        self.git("add", "pico/main.py")
        self.source.write_bytes(SOURCE)
        result, output = self.generate()
        self.assert_metadata(result, output, SOURCE, "yes")

    def test_source_absent_from_head_is_dirty(self):
        self.git("rm", "--quiet", "--cached", "pico/main.py")
        self.git("commit", "--quiet", "-m", "remove firmware")
        self.commit = self.git("rev-parse", "HEAD").stdout.strip()
        result, output = self.generate()
        self.assert_metadata(result, output, SOURCE, "yes")

    def test_refuses_to_overwrite_and_preserves_existing_output(self):
        result, output = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        original = output.read_bytes()
        result, _ = self.generate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Firmware build failed", result.stderr)
        self.assertEqual(output.read_bytes(), original)
        result = subprocess.run(
            [sys.executable, str(self.root / "pico" / "build_firmware.py"), str(self.source)],
            text=True, capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.source.read_bytes(), SOURCE)

    def test_missing_or_ambiguous_entry_point_fails_without_output(self):
        for source in (b"print('no entry point')\n", SOURCE + SOURCE):
            with self.subTest(source=source):
                self.source.write_bytes(source)
                result, output = self.generate()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("exactly one", result.stderr)
                self.assertFalse(output.exists())

    def test_missing_git_metadata_fails_without_output(self):
        shutil.rmtree(self.root / ".git")
        result, output = self.generate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Firmware build failed", result.stderr)
        self.assertFalse(output.exists())

    def test_output_must_be_named_main_py(self):
        result = subprocess.run(
            [sys.executable, str(self.root / "pico" / "build_firmware.py"), str(self.root / "wrong.py")],
            text=True, capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be named main.py", result.stderr)
        self.assertFalse((self.root / "wrong.py").exists())


if __name__ == "__main__":
    unittest.main()
