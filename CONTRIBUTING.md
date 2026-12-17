# How to Contribute

We would love to accept your patches and contributions to GemmaDex.

## Before you begin

### Sign our Contributor License Agreement

Contributions to this project must be accompanied by a
[Contributor License Agreement](https://cla.developers.google.com/about) (CLA).
You (or your employer) retain the copyright to your contribution; this simply
gives us permission to use and redistribute your contributions as part of the
project.

If you or your current employer have already signed the Google CLA (even if it
was for a different project), you probably don't need to do it again.

Visit <https://cla.developers.google.com/> to see your current agreements or to
sign a new one.

### Review our Community Guidelines

This project follows [Google's Open Source Community
Guidelines](https://opensource.google/conduct/).

## Contribution process

### Code Reviews

All submissions, including submissions by project members, require review. We
use [GitHub pull requests](https://docs.github.com/articles/about-pull-requests)
for this purpose.

### What we're looking for

- **Software** (`software/`): bug fixes, performance work on the Raspberry Pi 5,
  better offline knowledge retrieval, accessibility, and translations of the UI.
- **Hardware** (`hardware/`): print-tuning reports for other printers and
  filaments, fit fixes, alternative part sources, and clearer assembly steps.
- **Docs** (`docs/`): corrections, photos of your build, and wiring clarifications.

For anything larger than a small fix, please open an issue first so we can
discuss the approach before you invest time in it.

### Before you send a pull request

1. Run the software tests (no Raspberry Pi required; hardware-dependent tests
   are skipped automatically):

   ```bash
   python3 -m venv .venv && . .venv/bin/activate
   pip install numpy scipy pillow pygame-ce fastapi uvicorn python-multipart \
     pydantic requests pyserial pytest httpx
   SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m pytest software/tests -q
   ```

   If you change the docs or their generators in `docs/tools/`, also run:

   ```bash
   python3 docs/tools/build_assembly_md.py --check
   python3 docs/tools/build_wiring_md.py --check
   python3 docs/tools/check_docs_text.py docs software
   ```

2. Add the Apache 2.0 license header to any new source file (see any existing
   `.py` file for the exact text).
3. Do not commit model weights, Wikipedia ZIM files, databases, or personal
   captures (photos, audio, GPS logs). The setup scripts download models at
   install time; `.gitignore` already excludes the common cases.
4. If you change printable geometry, regenerate the affected STL files and
   describe the change and how you test-printed it in the pull request.

### Safety-related content

GemmaDex shows identification results and general reference information about
plants, fungi, and animals. Changes that touch toxicity, edibility, or medical
content (the field cards in `software/` and anything under
`third_party/project_nomad/`) need a cited source in the pull request. See
[docs/SAFETY.md](docs/SAFETY.md).
