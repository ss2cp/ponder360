# Verification for v0.1.0

The release was tested on an Apple silicon Mac running macOS 27.0.1, with Python 3.13.5, Apple Clang 21 and Homebrew FFmpeg 8.1.1. A fresh Python environment installed the pinned packages and compiled the C++ stitcher.

Two original legacy ONE X recordings from one camera body were used locally. Combining overlap from one take with gyro alignment from the other produced a camera-specific profile. Preparation with that profile produced a separate gravity sequence from each take’s own IMU. The workflow rejected an incomplete lens pair and rejected a profile with a mismatched camera fingerprint. Test footage, private profiles and local logs are not part of the release.

The first test take rendered a tagged 5760×2880 HEVC master with 1,098 frames at 30000/1001 fps. The master’s decoded audio matched the primary INSV. A keyframed eight-second portrait render from that master decoded successfully at 1080×1920 and the original frame rate. These checks cover the local pipeline. Follow the [Ponder setup instructions](PONDER.md) to try it in a new project.

Run the MP4 tagging regression tests from the repo root.

```sh
.venv/bin/python -m unittest discover -s tests -v
```
