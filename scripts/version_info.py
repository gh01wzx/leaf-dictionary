"""Writes build/version.txt: what Windows shows in the properties of Leaf.exe and in the task manager."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent


def text(version):
    numbers = (*(int(part) for part in version.split('.')), 0, 0, 0, 0)[:4]
    names = {'CompanyName': 'Leaf', 'FileDescription': 'Leaf', 'FileVersion': version, 'InternalName': 'Leaf',
             'OriginalFilename': 'Leaf.exe', 'ProductName': 'Leaf', 'ProductVersion': version}
    strings = ', '.join(f'StringStruct({name!r}, {value!r})' for name, value in names.items())
    return (f'VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),\n'
            f"  kids=[StringFileInfo([StringTable('080404b0', [{strings}])]), VarFileInfo([VarStruct('Translation', [0x0804, 1200])])])\n")


if __name__ == '__main__':
    version = re.search(r"^VERSION = '([^']+)'", (ROOT / 'server' / 'app.py').read_text(encoding='utf-8'), re.M)[1]
    (ROOT / 'build').mkdir(exist_ok=True)
    (ROOT / 'build' / 'version.txt').write_text(text(version), encoding='utf-8')
    print(f'Leaf {version}')
