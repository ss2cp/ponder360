# Verification

## Video editing defaults in v0.2.1

The Ponder skill uses the default video workflow for stitching, leveling, previews and reframing. Full masters copy the original AAC. Preview and portrait exports copy AAC from the selected picture range. The earlier loudness checks and attenuation remain available through `--review-audio`.

Local checks used the default workflow to render and decode tagged 1440×720 previews and 1080×1920 portrait reframes from nonzero ranges of a single-file 4K take and a paired 5.7K take. The automated tests compare AAC packet hashes across a stream-copy cut and cover the opt-in review audio workflow.

## Single-file 4K update

Two original 3840×1920 ONE X recordings from one camera were scanned as single-file 4K footage. A separate 5.7K recording from the same camera supplied motion for the 4K seam profile. Both 4K recordings produced tagged 1440×720 previews and 1080×1920 portrait exports. The preview checks covered the start of one recording and a nonzero frame range in the other. Both preview audio tracks matched their source timing by waveform correlation and passed the decoded true-peak check. The 5.7K path also produced a tagged preview from a nonzero frame range using a preexisting 5.7K profile.

The automated checks cover 4K and 5.7K input detection, rejection of an incomplete 5.7K pair, and correct sampling of both halves of a packed frame.

A complete 3,302-frame 4K take rendered as a tagged 3840×1920 H.264 master at 30000/1001 fps with source-matching decoded audio.

## Preview and audio update

The frame-range tests cover the default preview, bounds checking, matching gravity rows, and frame-by-frame agreement between a seeked stitch and the same frames from a complete synthetic stitch. The audio test renders deliberately over-range AAC, checks decoded true peak after the repair, and verifies that only audio is re-encoded on retry.

Local checks include four 360-frame previews and portrait exports at 30000/1001 fps, plus a 1,098-frame 5760×2880 HEVC master with source-matching decoded audio. The final preview path uses software H.264 and was tested with a tagged preview while the hardware encoder was busy. The four 1080×1920 portraits decoded with true peaks between −3.5 and −3.0 dBTP.

Local ONE X checks used the matching camera profile and motion data from each recording. A 19-minute recording passed full-input preparation, including checks on both lenses' frame timestamps. Previews from the beginning, middle and near the end decoded at 1440×720 and 30000/1001 fps, with no offset detectable by waveform correlation against the input audio. This comparison uses the recording's audio clock. Continuous full-length stitching, visual continuity and independent audiovisual sync across that recording still need verification.

## v0.1.0

The release was tested on an Apple silicon Mac running macOS 27.0.1, with Python 3.13.5, Apple Clang 21 and Homebrew FFmpeg 8.1.1. A fresh Python environment installed the pinned packages and compiled the C++ stitcher.

Two original legacy ONE X recordings from one camera body were used locally. Combining overlap from one take with gyro alignment from the other produced a camera-specific profile. Preparation with that profile produced a separate gravity sequence from each take’s own IMU. The workflow rejected an incomplete lens pair and rejected a profile with a mismatched camera fingerprint. Test footage, private profiles and local logs are not part of the release.

The first test take rendered a tagged 5760×2880 HEVC master with 1,098 frames at 30000/1001 fps. The master’s decoded audio matched the primary INSV. A keyframed eight-second portrait render from that master decoded successfully at 1080×1920 and the original frame rate. These checks cover the local pipeline. Follow the [Ponder setup instructions](PONDER.md) to try it in a new project.

Run the regression tests from the repo root after `setup.sh`.

```sh
.venv/bin/python -m unittest discover -s tests -v
```
