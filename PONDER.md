# Install the Ponder skill

First install the local command-line pipeline with `bash setup.sh` as described in the [README](README.md). Keep track of the full path to that folder on the computer running Ponder Desktop.

1. In Ponder Desktop open **Customize → Skills → New skill**. Name the skill **Ponder360**. [Ponder’s custom skill docs](https://ponder.ai/docs/core-concepts/how-ponder-works#skills)
2. Paste the instructions from [SKILL.md](SKILL.md), starting below the Markdown heading. Replace `<PONDER360_DIR>` with the absolute path on that computer. Save the skill.
3. In a new project import the original INSV files or tell Ponder where they are on disk. Ask it to use Ponder360 to identify the capture mode and run preparation only. Include the local profile path if the camera already has one.
4. Review the preparation result. For compatible input, ask Ponder to render a short tagged preview and reframe it. Ask for a full-resolution master when you are satisfied with the preview. If Ponder’s agent cannot run the local commands, use Terminal and import the result as media.

The Ponder skill provides instructions. Install the source and build the tools separately on each Mac. Ponder documents that it accepts `.insv` imports. Ponder360 uses the original file paths for its own format-specific stitching and leveling. [Ponder file formats](https://ponder.ai/docs/media/formats-proxies-log-footage)
