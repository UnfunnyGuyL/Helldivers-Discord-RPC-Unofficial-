#!/usr/bin/env bash
# Builds the app from public parts. Runs on Linux, or on Windows inside WSL.
# Needs: uv, pip, unzip, zip, gcc-mingw-w64-x86-64, nsis (3.09)
#   sudo apt install python3-pip unzip zip gcc-mingw-w64-x86-64 nsis
#   uv: https://docs.astral.sh/uv/
set -euo pipefail
shopt -s globstar nullglob
cd "$(dirname "$0")"
NAME="Helldivers Discord RPC (unofficial)"
rm -rf work out
mkdir -p work/wheels work/packages out
APP="out/$NAME"; RT="$APP/runtime"; LIB="$RT/Lib"; SP="$LIB/site-packages"
MINGW=x86_64-w64-mingw32

echo "1. Python 3.13.14 for Windows (python-build-standalone, fetched by uv)"
uv python install --quiet --no-bin --install-dir work/python cpython-3.13.14-windows-x86_64-none
mkdir -p "$APP"
cp -r work/python/cpython-3.13.14-windows-x86_64-none "$RT"

echo "2. Packages from PyPI"
pip download --quiet --no-deps --only-binary=:all: --platform win_amd64 --python-version 3.13 \
  --dest work/wheels --requirement requirements.txt
for w in work/wheels/*.whl; do unzip -qo "$w" -d work/packages; done

echo "3. Leave out what the app does not use"
rm -rf "$RT"/{BUILD,Scripts,include,libs,python} "$SP"
rm -rf "$LIB"/{ensurepip,idlelib,pydoc_data,sqlite3,turtledemo} "$LIB/dbm/sqlite3.py"
rm -f "$RT"/DLLs/{_test*,_ctypes_test,_sqlite3,sqlite3}*
rm -rf "$RT"/tcl/tix* "$RT"/tcl/tcl8.6/{msgs,tzdata} "$RT"/tcl/tk8.6/{demos,images,msgs}
mkdir -p "$SP"
for p in PIL mss numpy numpy.libs onnxruntime rapidfuzz; do
  cp -r "work/packages/$p" "$SP/"
done
cp -r work/packages/{mss,numpy,onnxruntime,pillow,rapidfuzz}-*.dist-info "$SP/"
cp work/packages/msvc_runtime-*.data/data/Scripts/{msvcp140,msvcp140_1,msvcp140_2,vcruntime140,vcruntime140_1}.dll "$RT/"
rm -rf "$SP"/onnxruntime/{datasets,quantization,tools,transformers} "$SP"/PIL/_avif.*
rm -rf "$SP"/numpy/*/**/tests "$SP"/numpy/{f2py,_core/include,random/lib}
rm -f "$SP"/**/*.pyi "$SP"/**/*.lib
find "$APP" -name __pycache__ -type d -prune -exec rm -rf {} +

echo "4. The two small programs in exe/"
(cd exe && $MINGW-windres app.rc -O coff -o ../work/app.o)
$MINGW-dlltool -d exe/py.def -l work/libpy.a
$MINGW-gcc -Os -s -municode -mwindows -Wall exe/launcher.c work/app.o -o "$APP/$NAME.exe"
$MINGW-gcc -Os -s -municode -mwindows -Wall exe/host.c work/app.o work/libpy.a -o "$RT/$NAME.exe"

echo "5. The app itself"
cp -r app lists models pictures README.txt "$APP/"

echo "6. The zip and the single exe"
(cd out && zip -qr9X "$NAME.zip" "$NAME")
mkdir -p work/installer
cp installer/app.nsi exe/app.ico work/installer/
cp -r "$APP" work/installer/files
VERSION=$(cd "$APP" && find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)
(cd work/installer && makensis -V2 -WX "-DVERSION=$VERSION" app.nsi)
mv "work/installer/$NAME.exe" out/
echo "Done, see the out folder."
