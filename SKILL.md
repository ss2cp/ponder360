---
name: ponder360
description: Stitch, level, preview, and reframe original Insta360 ONE X recordings in Ponder. Use for single-file 4K and paired 5.7K INSV footage.
---

# Ponder360

Use Ponder360 for original Insta360 ONE X INSV footage when the user wants a stitched spherical master or a virtual-camera reframe. The processing tools are installed on this computer at `<PONDER360_DIR>`. Read `README.md` and `camera.md` in that folder and run commands from it using `.venv/bin/python`.

Resolve the local paths of the original media and preserve the camera-generated names. Run `workflow.py` in scan-only mode to determine the capture layout, then run `--prepare-only` in a fresh output folder for the selected take. A 4K take uses one `_00_` file with both lens views. A 5.7K take uses an `_00_` and `_10_` pair. Use a matching locally generated profile if available. For a failed fit, explain the diagnostic and look for a seam reference from the same capture mode and a motion reference from the same camera. A scan match alone does not establish compatibility.

For short tests, use `workflow.py --preview` in a fresh output folder. Use `--start-frame` and `--frames` for a specific source interval. The preview command takes the matching gravity rows automatically. Use `workflow.py --render` for a full-resolution master with horizon leveling. Use `reframe.py` on the tagged preview or master for a flat 1080×1920 output. Use `--dry-run` to check timing and camera motion before rendering keyframed paths. The reframe range and camera path use seconds on the selected preview or master timeline.

Focus on the picture. Copy the original AAC soundtrack into full 360 masters, and carry the corresponding AAC packets through when exporting a preview or reframe. Leave audio edits and analysis to a separate request from the user.

Review both seams, near objects, the horizon, and camera motion. When Ponder supports recording provenance, record the source assets and the render recipe with the imported result. Keep the profile, original footage, preparation reports and renders local. Add outputs to the timeline when the user requests it.
