"""Pack the browser extension for a store: python scripts/build_extension.py

The stores give an extension its own ID and refuse the "key" that fixes ours, so the copy for them
leaves it out. See docs/extension-store.md for the texts and the steps.
"""
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def pack(target):
    source = ROOT / 'extension'
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    manifest.pop('key', None)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob('*')):
            if path.is_file():
                name = path.relative_to(source).as_posix()
                archive.writestr(name, json.dumps(manifest, ensure_ascii=False, indent=2) if name == 'manifest.json' else path.read_bytes())
    return manifest['version']


if __name__ == '__main__':
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'build'
    folder.mkdir(parents=True, exist_ok=True)
    version = json.loads((ROOT / 'extension' / 'manifest.json').read_text(encoding='utf-8'))['version']
    print(folder / f'leaf-extension-{version}.zip', pack(folder / f'leaf-extension-{version}.zip'))
