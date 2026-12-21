# Project NOMAD reference collections (third-party)

This folder contains **unmodified copies** of four JSON collection files from
[Project NOMAD](https://github.com/Crosstalk-Solutions/project-nomad) by
Crosstalk Solutions LLC, licensed under the **Apache License 2.0** (see
[`LICENSE`](LICENSE), copied from the upstream repository).

| File | Upstream path | Last upstream change | Used by GemmaDex |
|---|---|---|---|
| `collections/home_remedies.json` | `collections/home_remedies.json` | commit [`762a4a1`](https://github.com/Crosstalk-Solutions/project-nomad/commit/762a4a12adfa5338dcf306b093e92c4e2eac6d3e) (2026-08-04) | Yes: general first-aid reference cards (`software/rag_engine.py`) |
| `collections/natural_remedies.json` | `collections/natural_remedies.json` | commit [`762a4a1`](https://github.com/Crosstalk-Solutions/project-nomad/commit/762a4a12adfa5338dcf306b093e92c4e2eac6d3e) (2026-08-04) | Yes: herb reference cards (`software/rag_engine.py`) |
| `collections/conditions.json` | `collections/conditions.json` | commit [`762a4a1`](https://github.com/Crosstalk-Solutions/project-nomad/commit/762a4a12adfa5338dcf306b093e92c4e2eac6d3e) (2026-08-04) | Not at runtime (kept for reference) |
| `collections/wikipedia.json` | `collections/wikipedia.json` | commit [`885aebd`](https://github.com/Crosstalk-Solutions/project-nomad/commit/885aebd109dd95c4fce1c0e580478b065887fbe4) (2026-08-02) | Reference list of Kiwix Wikipedia ZIM downloads; `software/scripts/download_models.py` pins the same `wikipedia_en_top_mini_2026-06.zim` |

The files are byte-identical to upstream `main` at commit
[`c903da4`](https://github.com/Crosstalk-Solutions/project-nomad/commit/c903da48c97bc02f5cdfeff2ebcde00a82dfec8e)
(checked 2026-11-16).

## Content provenance

As stated inside the files:

- `home_remedies.json`: US government health guidance (CDC, NIH/NHLBI,
  MedlinePlus/NLM, FDA). Public domain (US government works).
- `natural_remedies.json`: NCCIH "Herbs at a Glance". Public domain (US
  government work).

## Important

These collections are **general information, not medical advice**. GemmaDex
shows them with a safety note and tells the user to consult a doctor or poison
control. See [`docs/SAFETY.md`](../../docs/SAFETY.md).

To update, copy the files again from upstream without editing them, and update
the commit references above.
