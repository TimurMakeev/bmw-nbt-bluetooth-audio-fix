"""Check the package from outside the repository, without a network or vehicle."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]


class DistributionTests(unittest.TestCase):
    def test_user_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'Проверка ZIP'
            archive = out / 'BMW-NBT.zip'
            subprocess.run([sys.executable, '-B', str(ROOT/'dev/package_release.py'), str(archive)],
                           cwd=tmp, check=True, capture_output=True)
            with zipfile.ZipFile(archive) as z:
                self.assertIsNone(z.testzip())
                for name in z.namelist():
                    parts = Path(name).parts
                    self.assertEqual(parts[0], archive.stem)
                    self.assertFalse(any(p.startswith('.') or p.startswith('test_')
                                         or p in ('dev', 'build', '__pycache__') for p in parts))
                z.extractall(out)
            kit = out / archive.stem
            self.assertEqual({p.name for p in kit.iterdir()},
                             {'app', 'docs', 'README.md', 'LICENSE', 'start.command', 'start.cmd'})
            subprocess.run([sys.executable, '-B', str(kit/'app/verify_bundle.py')],
                           cwd=tmp, check=True, capture_output=True)
            for path in (ROOT / 'docs/images').iterdir():
                if path.suffix in ('.jpg', '.png'):
                    self.assertEqual((kit/'docs/images'/path.name).read_bytes(), path.read_bytes())
