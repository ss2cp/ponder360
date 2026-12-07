# Ponder360

Use Ponder360 for legacy Insta360 ONE X paired INSV footage when the user wants a stitched spherical master or a virtual-camera reframe. The processing tools are installed on this computer at `<PONDER360_DIR>`. Read `README.md` and `camera.md` in that folder and run commands from it using `.venv/bin/python`.

Resolve the local paths of both original lens files from the user or the project’s media records. Keep both originals untouched. The assets must be the matching camera-generated `_00_` and `_10_` pair. Run `workflow.py` in scan-only mode first, then `--prepare-only` in a fresh output folder for the selected take. Use a matching locally generated profile if the user has one. A rejected pair or failed fit is a reason to explain the diagnostic and, when applicable, ask for an overlap reference and a motion reference from the same camera. A scan match alone does not establish compatibility.

When the user requests processing, use `workflow.py --render` in a fresh output folder to make a tagged 5760×2880 master with horizon leveling and the primary lens audio. Use `reframe.py` on the tagged master for a flat 1080×1920 output. Use `--dry-run` to check timing and camera motion before rendering keyframed paths. The selected range and camera path are in source-master seconds.

Review both seams, near objects, the horizon, and the picture and audio timing. When Ponder supports recording provenance, record both source assets and the render recipe with the imported result. Keep the profile, original footage, preparation reports and renders local. Add outputs to the timeline when the user requests it.
