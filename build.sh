#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
sdk=$(xcrun --show-sdk-path)
mkdir -p bin
xcrun clang++ -isysroot "$sdk" -I"$sdk/usr/include/c++/v1" -std=c++17 -O3 -ffast-math -fblocks stitch.cpp -o bin/stitch
