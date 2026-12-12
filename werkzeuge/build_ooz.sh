#!/usr/bin/env bash
# Baut rechner/bin/libooz.so aus ooz/ (GPLv3) fuer Linux/WSL (Gegenstueck zu build_ooz.bat).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$ROOT/rechner/bin"
g++ -O2 -shared -fPIC -w -o "$ROOT/rechner/bin/libooz.so" \
  "$ROOT/ooz/kraken_lib.cpp" "$ROOT/ooz/lzna.cpp" "$ROOT/ooz/bitknit.cpp"
echo "OK $ROOT/rechner/bin/libooz.so"
