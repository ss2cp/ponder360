# Portrait camera — Insta360 ONE X v1

`reframe.py` converts a tagged, stitched, square-pixel 2:1 equirectangular master to a **flat 1080×1920 (9:16) H.264 MP4** at the master's exact frame rate. It projects rectilinear views from the full sphere. Choose the camera angles or supply keyframes. The source must have a full equirectangular tag and consistent, zero-based constant-frame-rate timing. Use the tagged master, not the intermediate `encoded.mp4`.

## Camera coordinates

All angles are in degrees and refer to the pixels of the already leveled master:

| Value | Default | Convention |
|---|---:|---|
| `yaw` | 0° | `0` looks at the center longitude. Positive turns right, toward increasing panorama x. `180` and `-180` both look toward the left/right wrap seam. |
| `pitch` | +10° | `0` looks at the equator; positive looks down, negative looks up. Valid range: −90° to +90°. |
| `roll` | 0° | Positive rotates the resulting picture clockwise about the center of the view; it does not change where the center ray points. |
| `hfov` | 76° | **Horizontal** field of view of the portrait frame. Smaller values punch in. Valid range: 1° to 150°; very wide rectilinear views stretch at the edges. |

The view wraps horizontally through the panorama seam and clamps vertical sampling at the poles. The default view uses `--yaw 0 --pitch 10 --roll 0 --hfov 76`.

## Try without writing media

Requires the workflow Python environment (`requirements.txt`) and `ffprobe` on `PATH`; actual rendering also requires FFmpeg with `libx264` and AAC encoding. Run from the repo directory and replace the sample paths.

```sh
master="/path/to/Tagged 360 master.mp4"
.venv/bin/python reframe.py "$master" --dry-run

.venv/bin/python reframe.py "$master" \
  --yaw 35 --pitch -3 --roll 0 --hfov 66 --start 13.5 --end 21 \
  --output "$PWD/Portrait static.mp4" --dry-run
```

`--start` is inclusive, `--end` exclusive; both use zero-based master seconds, regardless of the range being rendered. Omit either to use that end of the clip. The first output frame is the first native frame at or after `--start`; the first native frame at or after `--end` is not included. The audio is cut to those frame boundaries on the same master clock and re-encoded to AAC. The output starts at time zero; the script does not fill intentionally late audio with unrelated sound. A master without audio produces a silent picture-only file. A trim late in the master can take longer to start: precise boundaries are selected by frame ordinal rather than by a fast seek.

## Animate the camera

Save a UTF-8 CSV with exactly `time,yaw,pitch,roll,hfov` as the header and strictly increasing times on the master clock. This example crosses the panorama wrap seam and needs a source at least 10 seconds long.

```csv
time,yaw,pitch,roll,hfov
0,135,10,0,76
3,170,8,0,72
6,185,4,2,65
10,215,8,0,74
```

```sh
.venv/bin/python reframe.py "$master" \
  --path "$PWD/camera.csv" --start 2 --end 9 \
  --output "$PWD/Portrait moving.mp4" --dry-run
```

Do not combine `--path` and static angle flags. The path holds the endpoint poses outside its keyed interval and uses shape-preserving cubic interpolation between knots; one row is a constant pose. Yaw and roll interpolate the numbers as written, without choosing the shortest route. Write `350 → 370` for a 20° right turn across the 0° heading, and `170 → 185` for a 15° right turn across the ±180° seam. Write `0 → 360` for one full turn, `0 → 720` for two, or use decreasing angles to turn left. Angles wrap for projection only. Space the keys for the motion you want. Check the dry-run peak speed and endpoints before rendering; large peaks usually mean a move is too short or a key is going the wrong way.

Remove `--dry-run` to write the MP4. It defaults to `MASTER_STEM - Portrait.mp4` beside the master. Supply `-o` / `--output` with a fresh `.mp4` path in an existing folder to choose a different name. Existing files are not overwritten. After a real render, review the first and last frames, seam crossings, subject framing, and picture/sound sync before import.

## Adjust residual roll in a shot

Use a fixed `--roll` value or add roll values to the camera path for the affected section. Check a straight reference near the middle of the shot. With nonzero pitch, vertical lines away from the middle can converge because of perspective. Keep the adjustment local to the shot and review it through the transition.

Portrait audio is re-encoded. The renderer checks decoded true peak and applies constant gain when a track needs headroom.
