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

"""Build a scientifically defensible test set from iNaturalist observations.

WHY NOT JUST USE MORE OF OUR OWN PHOTOS
---------------------------------------
Our 14-image set is too small to measure anything: at n=14, a 71% score has a
95% confidence interval of roughly +/-24 points. We cannot tell 60% from 85%.

DESIGN RULES (these are what make the result trustworthy)
---------------------------------------------------------
1. GROUND TRUTH IS INDEPENDENT OF US. We use only `quality_grade=research`
   observations, which means at least two-thirds of identifying community
   members agree on the species. We are not labelling our own test set.

2. THE SPECIES LIST IS NOT DRAWN FROM THE MODEL'S VOCABULARY. If we picked
   species by looking at what BioCLIP knows, we would be measuring our own
   cherry-picking. Instead we ask iNaturalist for the most-observed species in
   each taxonomic group - i.e. what a user is actually likely to photograph -
   and accept whatever comes back, including species the model may not cover.

3. STRATIFIED BY KINGDOM AND CLASS. A set that is 80% birds would tell us
   about birds, not about the device. We sample birds, insects, plants, fungi,
   mammals, reptiles and amphibians separately and report per-group scores.

4. FUNGI ARE OVER-SAMPLED ON PURPOSE. They are the safety-critical group and
   the one our previous model could not handle at all.

5. PHOTOS ARE REAL FIELD PHOTOS, not curated encyclopaedia shots - the same
   messy framing, lighting and occlusion the device will actually see.

6. LICENSING. Each photo's license code and observation id are recorded in
   manifest.json. By default only CC0 and CC-BY photos are requested (pass
   --licenses with additional iNaturalist license codes for a larger, local-only set). The photos are
   downloaded to your machine for local evaluation; do not commit them.

Usage:
  python3 software/tools/build_eval_set.py --out eval_set
  python3 software/tools/eval_classifiers.py --backend bioclip --manifest eval_set/manifest.json --root eval_set
"""

import argparse
import concurrent.futures
import json
import os
import time
import urllib.parse
import urllib.request

API = "https://api.inaturalist.org/v1"
UA = {"User-Agent": "gemmadex-eval/1.0 (open-source offline field guide; classifier evaluation)"}
PHOTO_LICENSES = "cc0,cc-by"

# Taxonomic groups sampled independently. iNaturalist taxon IDs are stable.
GROUPS = {
    "birds":      {"taxon_id": 3,      "n_species": 14},
    "insects":    {"taxon_id": 47158,  "n_species": 14},
    "plants":     {"taxon_id": 47126,  "n_species": 16},
    "fungi":      {"taxon_id": 47170,  "n_species": 20},   # over-sampled
    "mammals":    {"taxon_id": 40151,  "n_species": 8},
    "reptiles":   {"taxon_id": 26036,  "n_species": 6},
    "amphibians": {"taxon_id": 20978,  "n_species": 6},
    "arachnids":  {"taxon_id": 47119,  "n_species": 6},
}

# Fungi whose misidentification is dangerous. Included regardless of how
# commonly they are observed, because rarity in the dataset does not reduce
# the consequence of getting them wrong in the field.
#
# NOTE: this list controls TEST COVERAGE only. It never touches inference,
# scoring, or thresholds - the classifier is not told these are special.
SAFETY_CRITICAL = [
    "Amanita phalloides", "Amanita muscaria", "Amanita bisporigera",
    "Amanita ocreata", "Galerina marginata", "Chlorophyllum molybdites",
    "Omphalotus illudens", "Cantharellus cibarius", "Gyromitra esculenta",
    "Coprinus comatus", "Morchella esculenta", "Boletus edulis",
    "Conium maculatum", "Toxicodendron radicans", "Toxicodendron diversilobum",
    "Cicuta maculata", "Urtica dioica", "Heracleum mantegazzianum",
]


def get(path, **params):
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except Exception as e:
            if attempt == 3:
                print(f"   ⚠️ {path}: {e}")
                return {"results": []}
            time.sleep(1.5 * (attempt + 1))
    return {"results": []}


def top_species(taxon_id, n, place_id=None):
    """Most-observed species in a group - i.e. what people actually photograph."""
    p = {"taxon_id": taxon_id, "rank": "species", "quality_grade": "research",
         "per_page": min(n * 3, 200)}
    if place_id:
        p["place_id"] = place_id
    d = get("observations/species_counts", **p)
    out = []
    for r in d.get("results", []):
        t = r.get("taxon", {})
        name = t.get("name", "")
        if name and " " in name:
            out.append({"scientific": name, "taxon_id": t.get("id"),
                        "common": t.get("preferred_common_name", ""),
                        "observations": r.get("count", 0)})
        if len(out) >= n:
            break
    return out


def resolve(name):
    d = get("taxa", q=name, rank="species", per_page=1)
    for r in d.get("results", []):
        return {"scientific": r.get("name", name), "taxon_id": r.get("id"),
                "common": r.get("preferred_common_name", ""),
                "observations": r.get("observations_count", 0)}
    return None


def photos_for(taxon_id, n):
    """Distinct research-grade observations, one photo each.

    One photo per observation matters: several photos of the same individual
    would inflate apparent accuracy by testing the same subject repeatedly.

    We deliberately do NOT sort by votes/faves. The most-faved photos are the
    portfolio shots - perfect light, clean background, subject centred - which
    is precisely the opposite of what the device sees in the field. Default
    ordering gives us ordinary observations.
    """
    d = get("observations", taxon_id=taxon_id, quality_grade="research",
            photos="true", photo_license=PHOTO_LICENSES,
            per_page=n * 2)
    out = []
    seen = set()
    for o in d.get("results", []):
        if o.get("id") in seen:
            continue
        seen.add(o.get("id"))
        ph = (o.get("photos") or [])
        if not ph:
            continue
        url = ph[0].get("url", "").replace("square", "medium")
        if not url:
            continue
        out.append({"url": url, "obs_id": o.get("id"),
                    "license": ph[0].get("license_code", ""),
                    "lat": (o.get("geojson") or {}).get("coordinates", [None, None])[1],
                    "lon": (o.get("geojson") or {}).get("coordinates", [None, None])[0]})
        if len(out) >= n:
            break
    return out


def download(url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 5000:
        return True
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        if len(data) < 5000:
            return False
        with open(dest, "wb") as f:
            f.write(data)
        return True
    except Exception:
        return False


def main():
    global PHOTO_LICENSES
    ap = argparse.ArgumentParser(description="Download a stratified iNaturalist evaluation set")
    ap.add_argument("--out", default="eval_set")
    ap.add_argument("--licenses", default=PHOTO_LICENSES,
                    help="comma-separated iNaturalist photo license codes (default: cc0,cc-by)")
    ap.add_argument("--per-species", type=int, default=6)
    ap.add_argument("--place-id", type=int, default=0,
                    help="iNat place id to bias sampling, 0 = worldwide")
    args = ap.parse_args()
    PHOTO_LICENSES = args.licenses

    os.makedirs(args.out, exist_ok=True)
    manifest = []
    species_seen = set()

    print("selecting species (most-observed per group, research grade)")
    targets = []
    for group, cfg in GROUPS.items():
        sp = top_species(cfg["taxon_id"], cfg["n_species"],
                         args.place_id or None)
        for s in sp:
            if s["scientific"] in species_seen:
                continue
            species_seen.add(s["scientific"])
            s["group"] = group
            targets.append(s)
        print(f"   {group:<11} {len(sp):3d} species")

    print("adding safety-critical taxa")
    added = 0
    for name in SAFETY_CRITICAL:
        if name in species_seen:
            continue
        r = resolve(name)
        if r:
            species_seen.add(r["scientific"])
            r["group"] = "safety_critical"
            targets.append(r)
            added += 1
        time.sleep(0.4)
    print(f"   added {added}")

    print(f"\nfetching photos for {len(targets)} species "
          f"({args.per_species} each)")

    def fetch(t):
        photos = photos_for(t["taxon_id"], args.per_species)
        rows = []
        sd = os.path.join(args.out, t["scientific"].replace(" ", "_"))
        os.makedirs(sd, exist_ok=True)
        for i, p in enumerate(photos):
            dest = os.path.join(sd, f"{p['obs_id']}.jpg")
            if download(p["url"], dest):
                rows.append({"path": os.path.relpath(dest, args.out),
                             "scientific": t["scientific"],
                             "common": t.get("common", ""),
                             "group": t["group"],
                             "obs_id": p["obs_id"],
                             "license": p["license"],
                             "lat": p["lat"], "lon": p["lon"]})
        return t["scientific"], rows

    done = 0
    # iNaturalist throttles aggressively. At 6 workers we lost 6 species to
    # HTTP 429, which would have silently shrunk the test set rather than
    # failing loudly. 3 workers plus a short stagger stays under the limit.
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for name, rows in ex.map(fetch, targets):
            manifest.extend(rows)
            done += 1
            print(f"   [{done}/{len(targets)}] {name:<38} {len(rows)} photos",
                  end="\r")

    # Reconcile against what is actually on disk.
    #
    # Building the manifest purely from this run's successful downloads makes
    # the test set NON-MONOTONIC: a species that 429'd this time would drop out
    # even though a previous run already saved its photos. That silently
    # changes the denominator between runs, which makes two evaluations
    # incomparable. Anything present on disk under a known species directory is
    # valid test data, so we adopt it.
    known = {t["scientific"]: t for t in targets}
    have = {(r["path"]) for r in manifest}
    recovered = 0
    for t in targets:
        sd = t["scientific"].replace(" ", "_")
        d = os.path.join(args.out, sd)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".jpg"):
                continue
            rel = os.path.join(sd, fn)
            if rel in have:
                continue
            manifest.append({"path": rel, "scientific": t["scientific"],
                             "common": t.get("common", ""), "group": t["group"],
                             "obs_id": fn[:-4], "license": "",
                             "lat": None, "lon": None})
            recovered += 1
    if recovered:
        print(f"\n   recovered {recovered} images already on disk")

    # Species we never managed to photograph at all. Report them loudly -
    # a silently absent safety-critical taxon is exactly the kind of gap that
    # makes an evaluation look better than it is.
    got = {r["scientific"] for r in manifest}
    missing = [t["scientific"] for t in targets if t["scientific"] not in got]

    mf = os.path.join(args.out, "manifest.json")
    json.dump(manifest, open(mf, "w"), indent=1)

    by_group = {}
    for r in manifest:
        by_group[r["group"]] = by_group.get(r["group"], 0) + 1

    print(f"\n\n{'='*60}")
    print(f"images   : {len(manifest)}")
    print(f"species  : {len(got)}")
    for g, n in sorted(by_group.items(), key=lambda kv: -kv[1]):
        print(f"   {g:<18} {n:4d}")
    if missing:
        print(f"\nNO PHOTOS OBTAINED for {len(missing)} species:")
        for m in missing:
            print(f"   {m}  ({known[m]['group']})")
    print(f"manifest : {mf}")
    print("=" * 60)


if __name__ == "__main__":
    main()
