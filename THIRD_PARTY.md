# External software and format references

Ponder360 ships source and instructions. Install the following independently. Each dependency retains its own license and any bundled notices.

| Dependency | License or terms | Use |
| --- | --- | --- |
| [CPython](https://docs.python.org/3/license.html) | Python Software Foundation License and bundled notices | Command-line runtime |
| [NumPy](https://numpy.org/doc/stable/license.html) | BSD 3-Clause and bundled notices | Array and numeric operations |
| [SciPy](https://github.com/scipy/scipy/blob/main/LICENSE.txt) | BSD 3-Clause and bundled notices | Interpolation, optimization and rotations |
| [OpenCV on Wheels](https://pypi.org/project/opencv-python-headless/5.1.0.95/#licensing) | MIT packaging, Apache 2.0 OpenCV, and wheel-specific third-party notices | Feature matching, optical flow and remapping |
| [FFmpeg](https://ffmpeg.org/legal.html) | LGPL or GPL depending on its configuration. `libx264` support requires a GPL-enabled build. | External decode, encode and probe commands |
| [Apple developer tools](https://www.apple.com/legal/sla/) | Apple terms | Local C++ build, system dispatch, and the VideoToolbox hardware encoder used by FFmpeg |

The master’s MP4 metadata follows the [Spherical Video V2 specification](https://github.com/google/spatial-media/blob/master/docs/spherical-video-v2-rfc.md). The INSV parser uses the legacy trailer layout. For an independent public reference see the [telemetry-parser INSV implementation](https://github.com/AdrianEddy/telemetry-parser/tree/master/src/insta360). The release does not redistribute Ponder or Insta360 software, the FFmpeg executable, Python wheels, or compiled binaries.
