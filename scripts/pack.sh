#!/bin/bash
# Builds Leaf.app on a Mac and checks it. One command does everything:
#   ./scripts/pack.sh              build Leaf.app next to data/ and smoke-test it on disposable data
#   ./scripts/pack.sh --test       also run the unit and front-end tests first
#   ./scripts/pack.sh --no-smoke   skip the packaged smoke test
#   ./scripts/pack.sh --with-data  put the dictionaries inside Leaf.app (for the download: macOS runs a freshly
#                          downloaded app from another place, where a data folder beside it is not found)
# To run Leaf from this folder without building anything: ./start
# PyInstaller goes into build/mac-venv, so the system Python stays untouched. The Python of ./start is used when it is there.
# If packaging or the smoke test fails, the previous Leaf.app is restored.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
started=$SECONDS
run_tests=0
with_data=()
smoke=1
for option in "$@"; do
  case "$option" in
    --test) run_tests=1 ;;
    --no-smoke) smoke=0 ;;
    --with-data) with_data=(--add-data "$root/data/dictionary.sqlite3:data" --add-data "$root/data/learner.sqlite3:data") ;;
    *) echo "Unknown option: $option (use --test, --no-smoke or --with-data)" >&2; exit 2 ;;
  esac
done
step() { printf '\033[36m==> %s\033[0m\n' "$1"; }

python=""
for candidate in "$root/build/python/bin/python3" python3 python3.14 python3.13 python3.12 python3.11; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    python="$candidate"
    break
  fi
done
if [ -z "$python" ]; then
  echo "Leaf needs Python 3.11 or newer: https://www.python.org/downloads/macos/" >&2
  exit 1
fi
for required in data/dictionary.sqlite3 data/learner.sqlite3; do
  [ -f "$required" ] || { echo "Missing $required" >&2; exit 1; }
done

venv="$root/build/mac-venv"
if [ ! -x "$venv/bin/python" ]; then
  step 'Creating the build environment (build/mac-venv)'
  "$python" -m venv "$venv"
fi
if ! cmp -s scripts/build-requirements.txt "$venv/leaf-requirements.txt"; then
  step 'Installing PyInstaller'
  "$venv/bin/python" -m pip install --quiet -r scripts/build-requirements.txt
  cp scripts/build-requirements.txt "$venv/leaf-requirements.txt"
fi

if [ "$run_tests" = 1 ]; then
  step 'Running unit tests'
  "$python" -m unittest discover -s tests
  step 'Running front-end tests'
  node --test tests/test_requests.cjs tests/test_study.cjs tests/test_reading.cjs tests/test_window.cjs tests/test_wheel.cjs
fi

app="$root/Leaf.app"
previous=""
if [ -d "$app" ]; then
  previous="$root/Leaf.old-$(date +%Y%m%d-%H%M%S).app"
  mv "$app" "$previous"
fi
fail() {
  if [ -n "$previous" ] && [ -d "$previous" ]; then
    rm -rf "$app"
    mv "$previous" "$app"
    echo 'Restored the previous Leaf.app.'
  fi
  printf '\033[31mFAILED: %s\033[0m\n' "$1" >&2
  exit 1
}

step 'Packaging Leaf.app'
# Small files travel inside Leaf.app. The two large dictionaries (about 180 MB) stay in
# the data folder next to Leaf.app, the same layout as Leaf.exe on Windows.
rm -rf "$root/build/mac-dist"
"$python" scripts/pack_web.py || fail 'Could not collect the web files.'
PYTHONPATH="$root/vendor" "$venv/bin/python" -m PyInstaller --noconfirm --log-level WARN --windowed --name Leaf \
  --osx-bundle-identifier local.leaf.dictionary --icon "$root/icons/leaf.icns" \
  --distpath "$root/build/mac-dist" --workpath "$root/build/mac-work" --specpath "$root/build/mac" \
  --paths "$root/vendor" --hidden-import fsrs --exclude-module fsrs.optimizer \
  --exclude-module torch --exclude-module pandas --exclude-module numpy \
  --add-data "$root/build/web:web" --add-data "$root/extension:extension" --add-data "$root/data/manifest.json:data" --add-data "$root/data/insights.json:data" \
  --add-data "$root/licenses:licenses" --add-data "$root/definitions/core.json:definitions" \
  --add-data "$root/definitions/variants.json:definitions" --add-data "$root/definitions/gist.json:definitions" \
  ${with_data[@]+"${with_data[@]}"} \
  "$root/server/app.py" || fail 'Packaging failed.'
# The version for Finder; the signature covers it, so the app is signed again (on this Mac only, without an account).
version="$(sed -n "s/^VERSION = '\(.*\)'/\1/p" server/app.py)"
plist="$root/build/mac-dist/Leaf.app/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$version" "$plist" && plutil -replace CFBundleVersion -string "$version" "$plist" || fail 'Could not write the version.'
codesign --force --deep --sign - "$root/build/mac-dist/Leaf.app" 2>/dev/null && codesign --verify --deep --strict "$root/build/mac-dist/Leaf.app" || fail 'Could not sign Leaf.app.'
mv "$root/build/mac-dist/Leaf.app" "$app" || fail 'Could not move Leaf.app into place.'

if [ "$smoke" = 1 ]; then
  step 'Smoke-testing the packaged Leaf.app on disposable data'
  "$python" tests/packaged_smoke.py || fail 'Smoke test failed.'
fi

rm -rf "$root"/Leaf.old-*.app
printf '\033[32mBuilt Leaf.app in %ss. Keep it next to the data folder; your data is in ~/Documents/tools data/Leaf.\033[0m\n' "$((SECONDS - started))"
