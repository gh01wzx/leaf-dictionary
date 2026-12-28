"""Copies web/ to build/web for packaging, with the 180 small files for PDFs in one archive.

Leaf.exe unpacks itself at every start and each file costs time; almost no launch needs these.
"""
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent.parent
PARTS = ('cmaps', 'standard_fonts')


def main():
    target = ROOT / 'build' / 'web'
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(ROOT / 'web', target, ignore=lambda folder, names: PARTS if Path(folder).name == 'pdf' else ())
    with zipfile.ZipFile(target / 'pdf' / 'parts.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for part in PARTS:
            for file in sorted((ROOT / 'web' / 'pdf' / part).iterdir()):
                archive.write(file, f'{part}/{file.name}')
    print(f'{sum(1 for path in target.rglob("*") if path.is_file())} files in build/web')


if __name__ == '__main__':
    main()
