"""The Windows download: Leaf.exe with its files and the two dictionaries it needs beside it, in one folder."""
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent.parent
DATA = ('dictionary.sqlite3', 'learner.sqlite3')
START = """Leaf

1. 把整个 Leaf 文件夹解压出来，不要在压缩包里直接打开。
2. 双击 Leaf.exe。Windows 若提示“已保护你的电脑”，点“更多信息”，再点“仍要运行”（程序没有购买签名证书）。
3. data 和 program-… 两个文件夹要一直和 Leaf.exe 放在一起。想放到桌面上，请右键 Leaf.exe 建快捷方式。生词和复习记录在“文档/tools data/Leaf”，换新版本时不受影响。

1. Extract the whole Leaf folder; do not run it from inside the zip.
2. Double-click Leaf.exe. If Windows shows "Windows protected your PC", choose More info, then Run anyway (Leaf is not signed).
3. Keep the data and program-… folders next to Leaf.exe; for the desktop, make a shortcut to it. Your words are in Documents/tools data/Leaf and stay there when you update.
"""


def program_files(program):
    """The folder with the files of this Leaf.exe: its name is written in it."""
    return program.parent / re.search(rb'pyi-contents-directory (program-[\d-]+)', program.read_bytes())[1].decode()


def main():
    version = re.search(r"^VERSION = '([^']+)'", (ROOT / 'server' / 'app.py').read_text(encoding='utf-8'), re.M)[1]
    target = ROOT / 'build' / f'Leaf-{version}-windows.zip'
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.write(ROOT / 'Leaf.exe', 'Leaf/Leaf.exe')
        files = program_files(ROOT / 'Leaf.exe')
        for file in sorted(path for path in files.rglob('*') if path.is_file() and path.name != 'leaf-unpacked-here'):
            archive.write(file, f'Leaf/{file.relative_to(ROOT).as_posix()}')
        for name in DATA:
            archive.write(ROOT / 'data' / name, f'Leaf/data/{name}')
        for file in sorted((ROOT / 'licenses').iterdir()):
            archive.write(file, f'Leaf/licenses/{file.name}')
        archive.writestr('Leaf/README.txt', '\ufeff' + START.replace('\n', '\r\n'))
    print(target.relative_to(ROOT).as_posix(), round(target.stat().st_size / 1048576), 'MB')


if __name__ == '__main__':
    main()
