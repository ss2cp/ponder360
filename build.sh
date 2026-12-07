#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
sdk=$(xcrun --show-sdk-path)
mkdir -p bin
staged=$(mktemp bin/.stitch.XXXXXX)
trap 'rm -f "$staged"' EXIT
xcrun clang++ -isysroot "$sdk" -I"$sdk/usr/include/c++/v1" -std=c++17 -O3 -ffast-math -fblocks stitch.cpp -o "$staged"
chmod +x "$staged"
mv -f "$staged" bin/stitch
