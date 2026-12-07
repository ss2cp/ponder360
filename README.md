# Ponder360

Ponder360 is an experimental community skill and macOS command-line pipeline for original Insta360 ONE X footage. It stitches single-file 4K or paired-file 5.7K INSV footage into a tagged equirectangular MP4 with gyro and accelerometer horizon leveling. A separate tool projects that master into a 1080×1920 portrait clip with a fixed view or keyframed yaw, pitch, roll and horizontal field of view. The pipeline runs locally and does not require Insta360 Studio.

The workflow was developed with Ponder’s agent. Ponder360 is an independent project and is unaffiliated with Ponder or Insta360.

## Install on an Apple silicon Mac

Use macOS 15 or later for the pinned Python wheels, Python 3.13, Apple Command Line Tools (`xcode-select --install` if needed), and `ffmpeg` and `ffprobe` on your `PATH`. FFmpeg needs H.264 decoding, `libx264`, AAC encoding and the `ebur128` audio filter. Full 5.7K renders also need HEVC VideoToolbox encoding. The command-line tools use a local environment and don’t require a Ponder account. For Ponder setup see [Install the Ponder skill](PONDER.md).

Download and extract the release source or clone the repository. Run these commands from the extracted directory.

```sh
bash setup.sh
.venv/bin/python workflow.py --help
```

`setup.sh` installs the pinned packages in `.venv` and builds `bin/stitch` locally. Set `PYTHON` to the path to a Python 3.13 executable if it is installed under a different name.

## Scan and calibrate

Keep the camera-generated filenames intact. A 4K take has one `_00_` INSV containing both lens views. A 5.7K take needs its `_00_` and `_10_` companions in the same folder. The scan reports the layout. Select a take by its reported name if the folder has several recordings.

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

Omit both motion options to calibrate from one recording. Use `--select` for the seam reference and `--motion-select` for a separate motion take. If both recordings are in the same folder, `--motion-select` alone selects the motion reference. Choose the seam reference in the capture mode you plan to render. The motion reference can use either supported mode on the same camera.

Pass the resulting `profile.json` to `--prepare-only`, `--preview` or `--render` with `--profile`. A profile from the other capture mode can supply gyro alignment. Preparation then fits this take’s seam from its own footage. Each take supplies its own motion samples for leveling. Keep profiles and preparation outputs local.

## Preview a source range

A preview makes a tagged 1440×720 H.264 sphere. It uses the original lens frames and the matching gravity rows automatically. Software encoding lets previews run while the Mac's hardware encoder is busy. `--start-frame` is zero-based and `--frames` counts frames from that position. The default takes up to 360 frames from the start, about 12 seconds at the supported frame rate.

```sh
.venv/bin/python workflow.py '/path/to/insv-folder' \
  --profile '/path/to/calibration-folder/profile.json' \
  --preview --start-frame 300 --frames 360 --output '/path/to/new-preview-folder'
```

Omit `--profile` for a take that can pass independent calibration. Reframe the tagged preview using the same command as a master. Any camera path for a preview uses seconds relative to the preview's first frame. If the scan reports a missing 5.7K lens companion, use the original matching file from the card or another backup.

Previews and reframes copy AAC from the selected video range. The MP4 can retain AAC decoder preroll and end up to one audio packet past the last video frame. If a reframe input contains a different audio codec, Ponder360 encodes its tracks as AAC at their source levels. Pass `--review-audio` explicitly if you want the earlier review behavior that measures true peak and attenuates loud tracks.

## Render and reframe

Use a fresh output folder. Omit `--profile` if independent preparation passed on this take. The master is 3840×1920 H.264 for 4K and 5760×2880 HEVC for 5.7K.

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

- Supported inputs use the original ONE X firmware `v1.18.43_build1` at 30000/1001 fps. The 4K mode packs both fisheye views into a 3840×1920 H.264 stream. The 5.7K mode uses two synchronized 2880×2880 H.264 streams. Both need the camera’s original AAC track, type-19 lens metadata and IMU trailer. Compatibility testing covers one camera body. Other firmware, frame rates, Insta360 models, GoPro `.360` files and platforms need separate work.
- Calibration needs visible overlap and distinct camera rotations. Some clips need a matching local profile. Sustained acceleration, weak texture, close parallax, moving objects across a seam, exposure differences and lens coverage can degrade output even after numeric checks pass. Review both seams, the horizon and audio sync.
- Horizon leveling uses gyro and accelerometer samples. Absolute heading lock, rolling-shutter correction, FlowState and automatic subject tracking are outside this release.
- Full 4K renders use software H.264. Full 5.7K renders use the hardware HEVC encoder. Allow roughly 0.75 GB per minute for the 4K master and intermediate combined, or 1.5 GB per minute for 5.7K, plus space for the portrait. The pipeline validates the master tag, frame count, frame rate and the decoded AAC track. Full masters copy the original AAC. The portrait is an ordinary, flat video.

See [verification](VERIFICATION.md) and [dependency licenses](THIRD_PARTY.md). Source is available under the [MIT License](LICENSE).
