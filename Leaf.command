#!/bin/bash
# Double-click in Finder (or run ./Leaf.command) to start Leaf on a Mac from this folder.
# Closing the Leaf window stops it. Your data: ~/Documents/tools data/Leaf
# To build a Leaf.app you can keep in the Dock instead, run ./pack.sh once.
cd "$(dirname "$0")"
for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    exec "$candidate" app.py "$@"
  fi
done
echo "Leaf 需要 Python 3.11 或更新版本，请先安装：https://www.python.org/downloads/macos/"
echo "Leaf needs Python 3.11 or newer: https://www.python.org/downloads/macos/"
read -r -n 1 -p "按任意键关闭 · Press any key to close" _
