# Ponder360

Ponder360 is an experimental community skill and macOS command-line pipeline for original Insta360 ONE X footage. It stitches paired `.insv` lens feeds into a tagged 5760×2880 equirectangular HEVC video with gyro and accelerometer horizon leveling. A separate tool projects that master into a 1080×1920 portrait clip with a fixed view or keyframed yaw, pitch, roll and horizontal field of view. The pipeline runs locally and does not require Insta360 Studio.

The workflow was developed with Ponder’s agent. Ponder360 is an independent project and is unaffiliated with Ponder or Insta360.

## Install on an Apple silicon Mac

Use macOS 15 or later for the pinned Python wheels, Python 3.13, Apple Command Line Tools (`xcode-select --install` if needed), and `ffmpeg` and `ffprobe` on your `PATH`. FFmpeg needs H.264 decoding, HEVC VideoToolbox encoding, `libx264`, AAC encoding and the `ebur128` audio filter. The command-line tools use a local environment and don’t require a Ponder account. For Ponder setup see [Install the Ponder skill](PONDER.md).

Download and extract the release source or clone the repository. Run these commands from the extracted directory.

```sh
bash setup.sh
.venv/bin/python workflow.py --help
```

`setup.sh` installs the pinned packages in `.venv` and builds `bin/stitch` locally. Set `PYTHON` to the path to a Python 3.13 executable if it is installed under a different name.

## Scan and calibrate

Keep the original `_00_` and `_10_` companions together, with the camera-generated names intact. Start with a folder containing one take, or select the take by its name from the scan. Run from the Ponder360 directory and replace the example paths with your own.

```sh
.venv/bin/python workflow.py '/path/to/insv-folder'
.venv/bin/python workflow.py '/path/to/insv-folder' \
  --prepare-only --output '/path/to/new-prep-folder'
```

Preparation validates the camera metadata and estimates the seam and gyro alignment. It reads samples into memory and writes numeric results. If one clip has good seam overlap and another from the same camera has stronger rotation, use both to build a local profile:

```sh
.venv/bin/python workflow.py '/path/to/seam-reference-folder' \
  --calibrate --motion-source '/path/to/motion-reference-folder' \
  --output '/path/to/new-calibration-folder'
```

Omit `--motion-source` to calibrate both from the same take. Use `--select` or `--motion-select` if either folder has multiple takes. Pass the resulting `profile.json` to `--prepare-only`, `--preview` or `--render` with `--profile`. The profile is tied to the camera's serial and embedded optics. Each take still supplies its own motion samples for leveling. Keep profiles and preparation outputs local.

## Preview a source range

A preview makes a tagged 1440×720 H.264 sphere. It uses the original lens frames and the matching gravity rows automatically. Software encoding lets previews run while the Mac's hardware encoder is busy. `--start-frame` is zero-based and `--frames` counts frames from that position. The default takes up to 360 frames from the start, about 12 seconds at the supported frame rate.

```sh
.venv/bin/python workflow.py '/path/to/insv-folder' \
  --profile '/path/to/calibration-folder/profile.json' \
  --preview --start-frame 300 --frames 360 --output '/path/to/new-preview-folder'
```

Omit `--profile` for a take that can pass independent calibration. Reframe the tagged preview using the same command as a master. Any camera path for a preview uses seconds relative to the preview's first frame. If a lens companion is missing, use the original matching file from the card or another backup. The scan reports the missing lens and skips that take.

## Render and reframe

Use a fresh output folder. Omit `--profile` if independent preparation passed on this take.

```sh
.venv/bin/python workflow.py '/path/to/insv-folder' \
  --profile '/path/to/calibration-folder/profile.json' \
  --render --output '/path/to/new-render-folder'

.venv/bin/python reframe.py '/path/to/tagged-master.mp4' \
  --yaw 30 --pitch 10 --hfov 76 --start 0 --end 3 \
  --output '/path/to/portrait.mp4' --dry-run
```

Remove `--dry-run` to render the portrait. Use `--path examples/slow-turn.csv` in place of the static angle flags for a keyframed view. That example needs a master at least eight seconds long. See the [camera controls](camera.md) for timing and angle conventions.

## Compatibility and limitations

- The input check accepts the original ONE X in the legacy dual-file mode only. It expects firmware `v1.18.43_build1`, two synchronized 2880×2880 H.264 streams at 30000/1001 fps, a primary AAC track, legacy type-19 lens metadata and the original IMU trailer. Compatibility testing covers one camera body. Other firmware, recording modes, Insta360 models, GoPro `.360` files and platforms need separate work.
- Calibration needs visible overlap and distinct camera rotations. Some clips need a matching local profile. Sustained acceleration, weak texture, close parallax, moving objects across a seam, exposure differences and lens coverage can degrade output even after numeric checks pass. Review both seams, the horizon and audio sync.
- Horizon leveling uses gyro and accelerometer samples. Absolute heading lock, rolling-shutter correction, FlowState and automatic subject tracking are outside this release.
- Full 5.7K renders require an available HEVC VideoToolbox encoder. Allow roughly 1.5 GB per minute for the master and intermediate combined, plus space for the portrait. The pipeline validates the master tag, frame count, frame rate and the decoded AAC track. Full masters preserve the original AAC, including any peaks present in the source. Preview and portrait outputs re-encode audio, attenuate loud tracks with constant gain and verify that decoded AAC stays at or below −1 dBTP. The portrait is an ordinary, flat video.

See [verification](VERIFICATION.md) and [dependency licenses](THIRD_PARTY.md). Source is available under the [MIT License](LICENSE).
