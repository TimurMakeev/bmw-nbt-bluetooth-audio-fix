"""Build the user ZIP from the verified app and its documentation only."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'app/autostart/manifest.json'
EXTRAS = (
    MANIFEST, 'LICENSE', 'README.md', 'docs/NOTICE.md',
    'docs/images/nbt-install-menu.png', 'docs/images/nbt-rollback-menu.png',
    'docs/images/nbt-hu-menu.jpg',
)


def build(output):
    subprocess.run([sys.executable, '-B', str(ROOT/'app/verify_bundle.py')], check=True)
    files = json.loads((ROOT/MANIFEST).read_text(encoding='utf-8'))['files']
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted([*files, *EXTRAS]):
            path = ROOT/name
            if not path.resolve().is_relative_to(ROOT) or path.is_symlink():
                raise ValueError(name)
            archive.write(path, output.stem + '/' + name)
    print(hashlib.sha256(output.read_bytes()).hexdigest(), output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    build(parser.parse_args().output)
