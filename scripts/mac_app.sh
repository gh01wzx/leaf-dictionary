#!/bin/bash
# Makes build/Leaf.app, the Leaf in the Dock of a Mac. ./start does this; it takes a moment the first time and nothing later.
# macOS takes the name and the picture of a program from the folder it lies in, so this one holds a copy of the
# Python in build/python under the name Leaf. The program itself is read from this folder: an update needs no new Leaf.app.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
app="$root/build/Leaf.app"
python="$root/build/python/bin/python3"
inside="$app/Contents"
if cmp -s "$python" "$inside/MacOS/Leaf" && cmp -s icons/leaf.icns "$inside/Resources/leaf.icns" &&
   cmp -s scripts/mac_app.sh "$inside/Resources/mac_app.sh" && [ "$(readlink "$inside/lib")" = "$root/build/python/lib" ]; then exit 0; fi

new="$(mktemp -d "$root/build/app-new.XXXXXX")"
trap 'rm -rf "${new:?}"' EXIT
inside="$new/Leaf.app/Contents"
mkdir -p "$inside/MacOS" "$inside/Resources"
cp "$python" "$inside/MacOS/Leaf"
ln -s "$root/build/python/lib" "$inside/lib"               # Python finds its library beside itself
cp icons/leaf.icns scripts/mac_app.sh "$inside/Resources/"
# What the Dock, Spotlight and Finder start.
cat >"$inside/MacOS/open" <<END
#!/bin/sh
unset PYTHONHOME PYTHONPATH
cd "$root" && exec "\$(dirname "\$0")/Leaf" "$root/server/app.py" "\$@" >"$root/build/leaf.log" 2>&1 </dev/null
END
chmod +x "$inside/MacOS/open"
# NSAllowsLocalNetworking: the lookup window under the menu bar shows a page of Leaf's own server.
cat >"$inside/Info.plist" <<'END'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>local.leaf.source</string>
  <key>CFBundleName</key><string>Leaf</string>
  <key>CFBundleExecutable</key><string>open</string>
  <key>CFBundleIconFile</key><string>leaf</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
  <key>LSRequiresNativeExecution</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>NSDocumentsFolderUsageDescription</key><string>Leaf 的生词本、书和设置保存在“文稿”文件夹里。</string>
</dict></plist>
END
if [ -e "$app" ]; then mv "$app" "$new/old"; fi             # a Leaf that runs from it goes on; it is gone with the rest
mv "$new/Leaf.app" "$app"
