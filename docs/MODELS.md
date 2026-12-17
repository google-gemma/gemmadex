# Models and data

GemmaDex runs entirely on a Raspberry Pi 5 CPU. This page lists every model
and data file the software uses: what it is, where it comes from, its license
and its SHA-256 checksum. All checksums were taken from the publishers'
Hugging Face / Kiwix / GitHub listings at the pinned revisions on 2026-11-16 and
are enforced by [`software/scripts/download_models.py`](../software/scripts/download_models.py).

No model weights, Wikipedia text or third-party media are committed to this
repository. Files are downloaded (or, for the BioCLIP 2 encoder, exported) at
setup time into `GEMMADEX_MODELS_DIR` (default `~/.local/share/gemmadex/models`)
and `GEMMADEX_KB_DIR`.

## Summary

| Role | Model / data | Format | Size | License |
|---|---|---|---:|---|
| Narration, Q&A, geo disambiguation | Gemma 4 E2B-it, QAT Q4_0 | GGUF (llama.cpp) | 3.35 GB | Apache-2.0 |
| Visual species ID (image side) | BioCLIP 2 image encoder (ViT-L/14) | ONNX, INT8 or FP32 (exported) | 0.31 GB / 1.2 GB | MIT |
| Visual species ID (label side) | BioCLIP 2 text embeddings of TreeOfLife-200M species | NumPy float32 [867,455 x 768] + JSON | 2.75 GB | CC0-1.0 |
| Bird song ID | Perch 2.0 (ONNX conversion) | ONNX float32 + CSV labels | 0.41 GB | Apache-2.0 |
| Speech-to-text | faster-whisper tiny.en | CTranslate2 | 78 MB | MIT |
| Voice | Piper `en_US-bryce-medium` | ONNX (VITS) + JSON | 64 MB | MIT (repo), public-domain voice data |
| Portrait guard | YuNet face detector (2023mar) | ONNX | 0.23 MB | MIT |
| Offline encyclopedia | Wikipedia English "top" mini (Kiwix) | ZIM | 331 MB | CC BY-SA 4.0 |
| Optional | Gemma 4 E2B vision projector | GGUF | 0.99 GB | Apache-2.0 |
| Optional | Wikipedia English "all" mini (Kiwix) | ZIM | 12.5 GB | CC BY-SA 4.0 |
| Optional | Google AIY Vision birds / insects / plants classifiers | TFLite | ~12 MB | see below |

## Details

### Gemma 4 E2B-it (QAT Q4_0)

- **What:** Gemma 4 E2B, one of the Gemma open models from Google,
  instruction-tuned, quantization-aware-trained and stored as 4-bit Q4_0 GGUF.
- **Role:** Stage 2 narration grounded in local knowledge, voice/text Q&A, and
  optional JSON disambiguation between close geo candidates. Served by
  llama.cpp `llama-server` on `127.0.0.1:8080` (context 2048, 4 threads,
  flash attention). GemmaDex runs it **text-only**: species naming comes from
  BioCLIP 2, not from Gemma's vision tower.
- **Source:** [`google/gemma-4-E2B-it-qat-q4_0-gguf`](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf)
  at revision `675cff42a74c774d6cb76f76d8eacb49b48c9b93`.
- **Files:**
  - `gemma-4-E2B_q4_0-it.gguf`, 3,349,516,256 B,
    SHA-256 `fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634`
  - optional `gemma-4-E2B-it-mmproj.gguf`, 986,833,664 B,
    SHA-256 `021059cce659fe7f9170d5599761d7bbaf644b798dab9503aca30dc43e6beb14`
    (only loaded with `ENABLE_MMPROJ=1`)
- **License:** Apache 2.0 ([Gemma 4 license](https://ai.google.dev/gemma/apache_2);
  see also the Hugging Face model card).
- **Runtime:** [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT), built
  from tag `b10672` by `setup_pi.sh`.

### BioCLIP 2 image encoder

- **What:** The image tower of BioCLIP 2, a CLIP-style ViT-L/14 model trained
  with hierarchical taxonomic supervision on TreeOfLife-200M.
- **Role:** Stage 1 zero-shot visual ID. The photo embedding is compared by
  cosine similarity with the TreeOfLife species text embeddings, filtered by a
  rank-level field-observability prior and host-epithet leakage guard; the
  margin `top1 / (top1 + top2)` and hierarchical class/kingdom coherence
  (with a selective 0.60 reticle-zoom view when view 1 is uncertain) decide
  certain (>= 0.75), possible (>= 0.50), or an actionable abstention
  (`needs_focus`, `not_recognized`, or `no_subject`).
- **Website:** <https://imageomics.github.io/bioclip-2/>
- **Source:** [`imageomics/bioclip-2`](https://huggingface.co/imageomics/bioclip-2)
  (revision `2957b322090f9cb17ae72c71981c7218a28d81e0` at the time of writing;
  `open_clip_model.safetensors` SHA-256
  `b7b2bf6fbc95799e42630e394cf95803892ab447c1a8ab629dbc82fbeaf7dfef`).
- **Files (generated):** `bioclip2_image_int8.onnx` (dynamic INT8, ~308 MB,
  default on ARM), `bioclip2_image_fp32.onnx` + `.onnx.data` (~1.2 GB),
  `logit_scale.txt`. Produced by
  [`export_bioclip_onnx.py`](../software/scripts/export_bioclip_onnx.py);
  checksums depend on the PyTorch/ONNX versions used, so they are not pinned.
- **License:** MIT.
- **Citation:** Gu, J., Stevens, S., et al. "BioCLIP 2: Emergent Properties
  from Scaling Hierarchical Contrastive Learning." NeurIPS 2025.
  [arXiv:2505.23883](https://arxiv.org/abs/2505.23883).

### TreeOfLife-200M BioCLIP 2 text embeddings

- **What:** Precomputed BioCLIP 2 text embeddings for the 867,455 species
  labels of TreeOfLife-200M, plus the matching label list (taxonomy and common
  names).
- **Source:** dataset [`imageomics/TreeOfLife-200M`](https://huggingface.co/datasets/imageomics/TreeOfLife-200M)
  at revision `5f2dc493b3dc0e544438a04038ab15faa646b749`, folder `embeddings/`.
- **Files** (saved under `bioclip/full/`):
  - `txt_emb_bioclip-2.npy`, 2,664,821,888 B,
    SHA-256 `c72442de7b0cb7fcb55ab7ca08099d0f42fbd6769efe16ca64c1daa7a8b87db2`
  - `txt_emb_bioclip-2.json`, 91,586,174 B,
    SHA-256 `4648928b006f85d83d28e5a27074ca9363465d82e778d708b369c5eaf54b8ef5`
- **License:** CC0-1.0 (dataset card).
- **Citation:** same as BioCLIP 2 (the dataset was released with the paper).

### Perch 2.0 (ONNX)

- **What:** Google's Perch 2.0 bioacoustics classifier (14,795 classes, mostly
  birds) converted to ONNX. Input: 5 s of mono audio at 32 kHz. GemmaDex uses the
  label logits and keeps bird classes for its "listen" feature.
- **Source:** [`Calotriton/perch-v2-onnx`](https://huggingface.co/Calotriton/perch-v2-onnx)
  at revision `bb0f724ee99fa4e0dc3637d8bbdc6a0e26660480`, an unchanged copy of
  Justin Chu's conversion ([`justinchuby/Perch-onnx`](https://huggingface.co/justinchuby/Perch-onnx),
  commit `da88bf8c`) of the Kaggle model
  [`google/bird-vocalization-classifier`](https://www.kaggle.com/models/google/bird-vocalization-classifier),
  with the class lists from the Kaggle model's assets.
- **Files:**
  - `perch_v2.onnx`, 409,148,616 B,
    SHA-256 `bf0c8467a924cb074663970ca4a0ab1e143602121930209657d0dff5d5cefa1f`
  - `labels.csv`, 312,716 B,
    SHA-256 `e4d5c0397d8fb08bf90c6b13a34810af53504faad927e472fcc567793c9de057`
  - `perch_v2_ebird_classes.csv`, 147,890 B,
    SHA-256 `861aef71b679d8dcf07c0c71375188c46b680bd808c61a539f254dc21319bcc9`
- **License:** Apache-2.0.
- **Citation:** van Merriënboer, B., Dumoulin, V., Hamer, J., Harrell, L.,
  Burns, A., Denton, T. "Perch 2.0: The Bittern Lesson for Bioacoustics."
  [arXiv:2508.04665](https://arxiv.org/abs/2508.04665) (2025).

### faster-whisper tiny.en

- **What:** OpenAI Whisper `tiny.en` converted to CTranslate2 for
  [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT), run with
  INT8 compute on the CPU.
- **Role:** Offline transcription of spoken questions.
- **Source:** [`Systran/faster-whisper-tiny.en`](https://huggingface.co/Systran/faster-whisper-tiny.en)
  at revision `0d3d19a32d3338f10357c0889762bd8d64bbdeba`, saved under
  `whisper/faster-whisper-tiny.en/`.
- **Files:** `model.bin` (75,537,502 B, SHA-256
  `1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a`),
  `config.json` (`14b1b421a90349bc551b881461426b561a874049cb9e4c4864f2ca384f6a7cc5`),
  `tokenizer.json` (`929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df`),
  `vocabulary.txt` (`ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf`).
- **License:** MIT.
- **Citation:** Radford, A., et al. "Robust Speech Recognition via Large-Scale
  Weak Supervision." [arXiv:2212.04356](https://arxiv.org/abs/2212.04356) (2022).

### Piper voice `en_US-bryce-medium`

- **What:** A single-speaker US English VITS voice (22.05 kHz) from the Piper
  project. GemmaDex runs the ONNX model directly in ONNX Runtime and gets
  phonemes from the `espeak-ng --ipa` command-line tool (GPL-3.0, called as a
  separate process, not linked or redistributed). The Piper runtime itself is
  not required.
- **Source:** [`rhasspy/piper-voices`](https://huggingface.co/rhasspy/piper-voices)
  at revision `e9ab671f2a0e50a701b34361136ba3e6a3a9eb0c`, `en/en_US/bryce/medium/`.
- **Files:** `en_US-bryce-medium.onnx` (63,531,379 B, SHA-256
  `dc9caa6c313199ffb5ac698b6e542fa6cba388aeaf2731e25262e33b9810aef1`),
  `en_US-bryce-medium.onnx.json` (`7ceb1bc4af6d4e41b6d1edbb86c67e91e01eaa71f66db4cd0ae92ac704d415be`),
  `MODEL_CARD` (`96042c4ddbd405f6e40e2938b069987f4016a35832114bbefed1ed04242ee532`).
- **License:** repository MIT; the voice's training data is public domain
  (per its model card, recorded by the voice author).
- Other public-domain voices from the same repository (`kristin`, `norman`,
  `ljspeech`, medium quality) are picked up automatically if placed in
  `models/piper/`. Do not substitute voices whose data is licensed for
  use that excludes commercial projects.

### YuNet face detector

- **What:** OpenCV Zoo's tiny face detector, used through `cv2.FaceDetectorYN`
  to recognise selfies/portraits (which TreeOfLife-200M barely covers) so the
  device does not label a person as an animal.
- **Source:** [`opencv/face_detection_yunet`](https://huggingface.co/opencv/face_detection_yunet)
  at revision `3cc26e7f1014a5ee5d74a42acee58bafc9d0a310`.
- **File:** `face_detection_yunet_2023mar.onnx`, 232,589 B, SHA-256
  `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`.
- **License:** MIT (Copyright (c) 2020 Shiqi Yu).
- **Citation:** Wu, W., Peng, H., Yu, S. "YuNet: A Tiny Millisecond-level Face
  Detector." Machine Intelligence Research 20, 656-665 (2023).

### Wikipedia (Kiwix ZIM)

- **What:** Offline English Wikipedia packaged by [Kiwix](https://kiwix.org).
  `wiki_engine.py` reads article lead paragraphs with `zimdump` (zim-tools,
  GPL-3.0, run as a separate process) and caches summaries in
  `GEMMADEX_KB_DIR/wiki_cache.sqlite3`. The geo prior uses the distribution
  sentences; narration uses short extracts.
- **Files:** `wikipedia_en_top_mini_2026-06.zim` (331,421,691 B, SHA-256
  `2bcb45123f661b26ea6f1b1bf9d6b52caef6d2fb777507a0de3072b0c8df30ee`); optional
  `wikipedia_en_all_mini_2026-06.zim` (12,531,679,311 B, SHA-256
  `1d0f8178709481c831272d95f95dccc030e9193e38e732b86b1938ae2606226e`), both from
  `https://download.kiwix.org/zim/wikipedia/`.
- **License:** Wikipedia text is CC BY-SA 4.0 (and GFDL); attribution:
  Wikipedia contributors. The cache keeps each article URL. Neither the ZIM nor
  the cache is redistributed with this repository.

### Optional: Google AIY Vision classifiers

MobileNet TFLite classifiers for birds, insects and plants (about 4,000 taxa,
no fungi) published by Google on TensorFlow Hub / Kaggle Models (`google/aiy`).
They are used only when the BioCLIP 2 files are absent and are **not
downloaded** by the script. Check the license on the Kaggle model page before
redistributing them.

## Knowledge files in this repository

| File | Origin | License |
|---|---|---|
| [`software/knowledge_base/field_cards.json`](../software/knowledge_base/README.md) | Written for this project; **not expert-reviewed** | Apache-2.0 |
| [`third_party/project_nomad/collections/*.json`](../third_party/project_nomad/README.md) | Project NOMAD (Crosstalk Solutions LLC), unmodified; text from US-government public-domain sources | Apache-2.0 |
| [`software/tests/fixtures/distribution_notes.json`](../software/tests/fixtures/distribution_notes.json) | Short project-authored range notes for tests | Apache-2.0 |

## Media that must not be added

Demo photos, bird-song recordings and evaluation sets used during development
came from sources with mixed licenses, some of which exclude commercial use (for example
iNaturalist observations, xeno-canto recordings and research video datasets).
They are **not** part of this repository. Use your own recordings, or build a
local evaluation set with
[`software/tools/build_eval_set.py`](../software/tools/build_eval_set.py), which
records each photo's license and observation id and defaults to CC0 / CC-BY.
