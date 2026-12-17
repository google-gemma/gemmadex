#!/usr/bin/env python3
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Model-agnostic species-classifier evaluation harness.

PURPOSE
-------
We are going to swap classifiers (AIY MobileNet -> BioCLIP -> BioCLIP-2 ->
possibly something we fine-tune ourselves). Comparing them is only meaningful
if every model is judged by identical rules, so this harness owns the rules and
the models stay dumb score-producers.

TWO NON-NEGOTIABLE DESIGN RULES
-------------------------------
1. NO PER-SPECIES THRESHOLDS. A backend is given exactly two global numbers -
   `certain` and `possible` - that apply to every taxon equally. Per-species
   tuning is unbounded work, and worse, it silently overfits to whichever test
   photos we happen to own. `audit_no_species_specific_logic()` enforces this
   by scanning backend source for hardcoded binomials.

2. THRESHOLDS ARE SWEPT, NOT PICKED. Reporting accuracy at one hand-chosen
   threshold invites fooling ourselves. We sweep the whole range and report the
   precision/recall tradeoff, so the operating point is an explicit decision
   with visible cost.

METRICS
-------
Ordinary top-1 accuracy is the wrong target for a field device that can abstain.
We care about:
  * certain_precision - of the IDs we asserted, how many were right. This is
    the safety metric. A wrong confident answer about a mushroom is the worst
    thing this device can do.
  * coverage          - how often we said anything at all.
  * silent_failures   - asserted confidently AND wrong. Must be zero.
"""

import argparse
import csv
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
SOFTWARE_DIR = os.path.dirname(HERE)
if SOFTWARE_DIR not in sys.path:
    sys.path.insert(0, SOFTWARE_DIR)

# Legacy default ground truth for optional local demo photos (not shipped; prefer
# --manifest from build_eval_set.py). Scientific names only - common names vary by region and are a
# poor key. `None` means "no model we are testing is expected to cover this",
# which is currently true of fungi.
GROUND_TRUTH: Dict[str, Optional[str]] = {
    "test_assets/non_birds/monarch.jpg": "Danaus plexippus",
    "test_assets/non_birds/dandelion.jpg": "Taraxacum officinale",
    "test_assets/non_birds/stinging_nettle.jpg": "Urtica dioica",
    "test_assets/non_birds/poison_ivy.jpg": "Toxicodendron radicans",
    "test_assets/non_birds/death_cap.jpg": "Amanita phalloides",
    "test_assets/non_birds/chanterelle.jpg": "Cantharellus cibarius",
    "test_assets/cardinal.jpg": "Cardinalis cardinalis",
    "test_assets/blue_jay.jpg": "Cyanocitta cristata",
    "test_assets/goldfinch.jpg": "Spinus tristis",
    "test_assets/hawk.jpg": "Buteo jamaicensis",
    "test_assets/sandpiper.jpg": "Calidris bairdii",
    "test_assets/song_sparrow.jpg": "Melospiza melodia",
    "test_assets/barn_swallow.jpg": "Hirundo rustica",
    "test_assets/pigeon.jpg": "Patagioenas fasciata",
}

# Getting the genus right on a hard photo is genuinely useful in the field, so
# we track it separately rather than scoring it as a flat miss.
def genus(name: str) -> str:
    return (name or "").split()[0] if name else ""


def binomial(name: str) -> str:
    """Reduce a taxon name to genus + species.

    Models with deep label spaces return trinomials - BioCLIP-2 answers
    "Hirundo rustica erythrogaster" for a barn swallow, which is the American
    subspecies and is MORE precise than our binomial ground truth, not wrong.
    Scoring that as a failure would invent a defect that does not exist, so we
    compare at binomial rank. Genuine confusions like Toxicodendron radicans vs
    T. vernix still differ at this rank and are still counted as misses.
    """
    parts = (name or "").split()
    return " ".join(parts[:2]).lower() if len(parts) >= 2 else (name or "").lower()


BINOMIAL = re.compile(r"\b[A-Z][a-z]{2,}\s+[a-z]{3,}\b")


def audit_no_species_specific_logic(paths: List[str]) -> List[str]:
    """Fail loudly if a backend hardcodes species names in its decision logic.

    Catches the slow slide into "well, just special-case Amanita" that turns a
    classifier into an unmaintainable pile of exceptions.
    """
    problems = []
    for path in paths:
        if not os.path.exists(path):
            continue
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            code = line.split("#", 1)[0]
            if any(k in code for k in ("if ", "elif ", "==", "in (", "in [")):
                for m in BINOMIAL.findall(code):
                    problems.append(f"{path}:{n}: species-specific logic: {m!r}")
    return problems


class AIYBackend:
    name = "aiy-mobilenetv2"
    source_files = ["species_classifier.py"]

    def __init__(self):
        from species_classifier import SpeciesClassifier
        # Thresholds are applied by the harness, not the model, so we disable
        # the backend's own gating by flooring both tiers.
        self.clf = SpeciesClassifier(certain=0.0, possible=0.0, prefer_backend="aiy")

    def predict(self, image_path: str) -> Dict[str, Any]:
        r = self.clf.classify(image_path, top_k=5)
        return {"candidates": [
            {"scientific": c["scientific"], "score": c["confidence"]}
            for c in r["candidates"]], "elapsed_ms": r["elapsed_ms"]}


class BioCLIPBackend:
    """Zero-shot CLIP-style backend. Works for BioCLIP v1 and v2."""
    source_files = ["bioclip_backend.py"]

    def __init__(self, model_id: str, onnx_path: str = "",
                 official_dir: str = "", kingdom: str = ""):
        from bioclip_backend import BioCLIPClassifier
        self.clf = BioCLIPClassifier(model_id=model_id, onnx_path=onnx_path)
        self.name = self.clf.name
        if official_dir:
            self.clf.load_official_embeddings(
                os.path.join(official_dir, "txt_emb_bioclip-2.json"),
                os.path.join(official_dir, "txt_emb_bioclip-2.npy"),
                kingdom=kingdom)
            self.name += f"-full{len(self.clf.labels)}"
            if kingdom:
                self.name += f"-{kingdom}"

    def predict(self, image_path: str) -> Dict[str, Any]:
        return self.clf.predict(image_path)


def load_manifest(path: str) -> List[Dict[str, str]]:
    """Load a test set built by build_eval_set.py.

    Returns records with a `group` field so we can report per-taxon-group
    scores. An aggregate number over a set that is 40% birds mostly tells you
    about birds.
    """
    data = json.load(open(path, encoding="utf-8"))
    return [{"path": r["path"], "truth": r["scientific"],
             "group": r.get("group", "all"), "common": r.get("common", "")}
            for r in data]


def legacy_items() -> List[Dict[str, str]]:
    return [{"path": p, "truth": t, "group": "legacy", "common": ""}
            for p, t in GROUND_TRUTH.items()]


def wilson(k: int, n: int, z: float = 1.96):
    """95% confidence interval for a proportion (Wilson score interval).

    Used instead of the textbook normal approximation because at the sample
    sizes we can realistically download - a few dozen images per group - the
    normal approximation produces nonsense such as intervals extending past
    100% or below 0%. Wilson stays inside [0,1] and behaves near the extremes,
    which is exactly where our fungi and safety-critical numbers will sit.
    """
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return (max(0.0, c - h), min(1.0, c + h))


def run_predictions(backend, items, root, progress=True) -> List[Dict[str, Any]]:
    """One forward pass per image, cached.

    Kept separate from scoring on purpose. The threshold sweep evaluates ~19
    operating points; if scoring re-ran the model we would pay 19x for the same
    embeddings. On a 500-image set with BioCLIP-2 that is the difference
    between minutes and hours.
    """
    preds = []
    n = len(items)
    for i, it in enumerate(items, 1):
        path = os.path.join(root, it["path"])
        if not os.path.exists(path):
            continue
        try:
            out = backend.predict(path)
        except Exception as e:                       # a corrupt download
            print(f"\n⚠️ {it['path']}: {e}", file=sys.stderr)
            continue
        cands = out.get("candidates") or []
        preds.append({
            "image": it["path"], "truth": it["truth"], "group": it["group"],
            "pred": cands[0]["scientific"] if cands else "",
            "score": cands[0]["score"] if cands else 0.0,
            "cosine": cands[0].get("cosine", 0.0) if cands else 0.0,
            "margin": out.get("margin", 0.0),
            "in_top5": bool(any(binomial(c["scientific"]) == binomial(it["truth"])
                                for c in cands)),
            "elapsed_ms": out.get("elapsed_ms", 0),
        })
        if progress and (i % 10 == 0 or i == n):
            print(f"   {i}/{n}", end="\r", flush=True)
    if progress:
        print(" " * 30, end="\r")
    return preds


def confidence_of(p: Dict[str, Any], metric: str) -> float:
    return {"cosine": p["cosine"], "margin": p["margin"]}.get(metric, p["score"])


def score(preds, certain: float, possible: float, metric: str) -> Dict[str, Any]:
    """Apply global thresholds and compute the metrics we actually care about."""
    rows = []
    for p in preds:
        c = confidence_of(p, metric)
        rows.append({**p, "conf": c,
                     "tier": ("certain" if c >= certain
                              else "possible" if c >= possible else "unknown"),
                     "exact": binomial(p["pred"]) == binomial(p["truth"]),
                     "genus_ok": (genus(p["pred"]).lower()
                                  == genus(p["truth"]).lower()
                                  and bool(p["pred"]))})
    n = len(rows)
    asserted = [r for r in rows if r["tier"] == "certain"]
    right = [r for r in asserted if r["exact"]]
    wrong = [r for r in asserted if not r["exact"]]
    return {
        "n": n,
        "rows": rows,
        "top1": sum(r["exact"] for r in rows) / n if n else 0.0,
        "top1_ci": wilson(sum(r["exact"] for r in rows), n),
        "top5": sum(r["in_top5"] for r in rows) / n if n else 0.0,
        "genus": sum(r["genus_ok"] for r in rows) / n if n else 0.0,
        "coverage": len(asserted) / n if n else 0.0,
        "precision": len(right) / len(asserted) if asserted else float("nan"),
        "precision_ci": wilson(len(right), len(asserted)),
        "silent_failures": wrong,
        "median_ms": (sorted(r["elapsed_ms"] for r in rows)[n // 2]
                      if n else 0),
    }


def by_group(res) -> Dict[str, Dict[str, Any]]:
    groups: Dict[str, List[Any]] = {}
    for r in res["rows"]:
        groups.setdefault(r["group"], []).append(r)
    out = {}
    for g, rows in groups.items():
        n = len(rows)
        k = sum(r["exact"] for r in rows)
        a = [r for r in rows if r["tier"] == "certain"]
        ok = sum(r["exact"] for r in a)
        out[g] = {"n": n, "top1": k / n, "ci": wilson(k, n),
                  "top5": sum(r["in_top5"] for r in rows) / n,
                  "coverage": len(a) / n,
                  "precision": ok / len(a) if a else float("nan"),
                  "silent": len(a) - ok}
    return out


def pct(x) -> str:
    return "  n/a" if x != x else f"{x*100:5.1f}%"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="aiy",
                    choices=["aiy", "bioclip", "bioclip2"])
    ap.add_argument("--onnx", default="", help="ONNX image-encoder path")
    ap.add_argument("--official-dir", default="",
                    help="dir with txt_emb_bioclip-2.{json,npy} "
                         "(the real 867k-taxon label space)")
    ap.add_argument("--kingdom", default="",
                    help="restrict label space, e.g. Fungi")
    ap.add_argument("--manifest", default="",
                    help="manifest.json from build_eval_set.py; "
                         "defaults to the small legacy 14-image set")
    ap.add_argument("--root", default=".")
    ap.add_argument("--limit", type=int, default=0,
                    help="cap images (smoke tests only - biases results)")
    ap.add_argument("--certain", type=float, default=0.60)
    ap.add_argument("--possible", type=float, default=0.35)
    ap.add_argument("--metric", default="score",
                    choices=["score", "cosine", "margin"],
                    help="confidence signal used for gating")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    if args.manifest:
        items = load_manifest(args.manifest)
        root = args.root if args.root != "." else os.path.dirname(args.manifest)
    else:
        items = legacy_items()
        root = args.root
    if args.limit:
        items = items[::max(1, len(items) // args.limit)][:args.limit]

    if args.backend == "aiy":
        backend = AIYBackend()
    elif args.backend == "bioclip":
        backend = BioCLIPBackend("hf-hub:imageomics/bioclip", args.onnx,
                                 args.official_dir, args.kingdom)
    else:
        backend = BioCLIPBackend("hf-hub:imageomics/bioclip-2", args.onnx,
                                 args.official_dir, args.kingdom)

    problems = audit_no_species_specific_logic(
        [os.path.join(SOFTWARE_DIR, f) for f in getattr(backend, "source_files", [])])
    print("=" * 74)
    if problems:
        print("❌ SPECIES-SPECIFIC LOGIC DETECTED - thresholds must stay global")
        for p in problems:
            print("   ", p)
    else:
        print("✅ audit: no hardcoded per-species logic in backend")
    print("=" * 74)

    print(f"\nrunning {len(items)} images through {backend.name}")
    t0 = time.time()
    preds = run_predictions(backend, items, root)
    wall = time.time() - t0

    res = score(preds, args.certain, args.possible, args.metric)
    lo, hi = res["top1_ci"]
    plo, phi = res["precision_ci"]

    print(f"\nbackend           {backend.name}")
    print(f"metric            {args.metric}")
    print(f"thresholds        certain>={args.certain}  possible>={args.possible}"
          f"   (global, applied to every taxon)")
    print(f"images            {res['n']}    median {res['median_ms']} ms"
          f"    wall {wall:.0f}s\n")

    print(f"top-1 exact          {pct(res['top1'])}   "
          f"95% CI [{lo*100:.1f}, {hi*100:.1f}]")
    print(f"top-5 exact          {pct(res['top5'])}")
    print(f"genus correct        {pct(res['genus'])}")
    print(f"coverage (asserted)  {pct(res['coverage'])}")
    print(f"precision when certain {pct(res['precision'])} "
          f"95% CI [{plo*100:.1f}, {phi*100:.1f}]")
    print(f"silent failures      {len(res['silent_failures'])}"
          f"  (confident AND wrong - this is the number that matters)")

    print(f"\n{'group':<18} {'n':>4} {'top1':>7} {'95% CI':>16} {'top5':>7}"
          f" {'cover':>7} {'prec':>7} {'silent':>7}")
    print("-" * 82)
    for g, s in sorted(by_group(res).items(), key=lambda kv: -kv[1]["n"]):
        c0, c1 = s["ci"]
        print(f"{g:<18} {s['n']:4d} {pct(s['top1']):>7} "
              f"[{c0*100:5.1f},{c1*100:5.1f}] {pct(s['top5']):>7}"
              f" {pct(s['coverage']):>7} {pct(s['precision']):>7}"
              f" {s['silent']:7d}")

    if res["silent_failures"]:
        print(f"\nSILENT FAILURES - asserted confidently and wrong "
              f"({len(res['silent_failures'])}):")
        for r in sorted(res["silent_failures"],
                        key=lambda r: -r["conf"])[:25]:
            print(f"   {r['conf']:.3f} {r['group']:<16} {r['truth']:<32}"
                  f" -> {r['pred']}")

    if args.sweep:
        print("\nthreshold sweep (one global threshold, no per-species tuning)")
        print(f"{'thresh':>7} {'coverage':>9} {'precision':>10} {'silent':>8}")
        t = 0.05
        while t <= 0.95 + 1e-9:
            s = score(preds, t, t / 2, args.metric)
            print(f"{t:7.2f} {pct(s['coverage']):>9} {pct(s['precision']):>10}"
                  f" {len(s['silent_failures']):8d}")
            t += 0.05

    if args.json:
        with open(args.json, "w") as f:
            json.dump({"backend": backend.name, "metric": args.metric,
                       "summary": {k: v for k, v in res.items()
                                   if k not in ("rows", "silent_failures")},
                       "by_group": by_group(res), "rows": res["rows"]}, f,
                      indent=1, default=str)
        print(f"\nwrote {args.json}")


if __name__ == "__main__":
    main()
