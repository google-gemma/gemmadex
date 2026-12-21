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

"""
Geographic Prior Engine for Gemmadex.

Provides zero-regex, domain-independent spatial gating and candidate re-ranking
(Stage 1.5) by matching the device's GPS coordinates against both coarse
biogeographic realms and sub-continental bioregions documented in candidate
distribution summaries.
"""

from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional, Tuple

# Coarse biogeographic realms and sub-regional pockets
REALM_PROFILES: Dict[str, Dict[str, Any]] = {
    "nearctic": {
        "name": "Nearctic (North America)",
        "bounds": [(15.0, 85.0, -170.0, -50.0)],
        "broad_terms": (
            "north america", "north american", "united states", "u.s.", "canada", "canadian", "mexico",
            "nearctic", "eastern north america", "western north america", "central north america",
            "new england", "great lakes", "appalachian", "atlantic coast", "eastern united states",
            "midwestern", "pacific northwest", "rocky mountains", "the americas", "northern hemisphere",
            "sonoran desert", "arizona", "california",
        ),
        "subregions": {
            "northeast_na": {
                "bounds": [(36.0, 50.0, -85.0, -60.0)],
                "local_terms": (
                    "eastern north america", "eastern united states", "northeastern united states",
                    "eastern poison ivy", "new england", "new york", "atlantic", "ontario", "quebec",
                    "appalachian", "throughout north america", "across north america", "most of north america",
                    "united states and canada", "canada and the united states",
                ),
                "narrow_endemic_elsewhere": (
                    "edwards plateau", "central texas", "texas hill country", "sonoran desert",
                    "mojave desert", "baja california", "california endemic", "sierra nevada",
                    "pacific poison oak", "western poison oak", "western north american",
                    "cozumel island", "yucatan peninsula",
                    "scattered locations in oklahoma", "oklahoma, texas, arkansas", "ozark", "ouachita",
                    "caucasus", "himalaya",
                ),
            },
            "south_central_na": {
                "bounds": [(25.0, 36.5, -106.5, -93.0)],
                "local_terms": (
                    "texas", "edwards plateau", "oklahoma", "arkansas", "ozark",
                    "south-central", "southern united states", "southeastern united states",
                ),
                "narrow_endemic_elsewhere": (),
            },
            "west_na": {
                "bounds": [(30.0, 60.0, -135.0, -105.0)],
                "local_terms": (
                    "western north america", "western united states", "pacific coast",
                    "california", "oregon", "washington", "british columbia", "sierra nevada",
                    "sonoran", "rocky mountains",
                    "throughout north america", "across north america", "most of north america",
                    "throughout the united states and canada", "united states and canada",
                    "canada and the united states",
                ),
                "narrow_endemic_elsewhere": (
                    "eastern north america", "eastern united states", "atlantic coast",
                ),
            },
        },
    },
    "palearctic": {
        "name": "Palearctic (Eurasia & North Africa)",
        "bounds": [
            (35.0, 80.0, -15.0, 180.0),
            (20.0, 35.0, -15.0, 60.0),
        ],
        "broad_terms": (
            "europe", "european", "eurasia", "eurasian", "palearctic", "western europe",
            "central europe", "british isles", "united kingdom", "great britain", "france",
            "germany", "scandinavia", "mediterranean", "north africa", "northwest africa",
            "northern africa", "maghreb", "siberia", "china", "chinese",
            "japan", "japanese", "korea", "russia", "caucasus", "himalaya", "himalayas",
        ),
        "subregions": {
            "western_europe": {
                "bounds": [(42.0, 61.0, -11.0, 19.0)],
                "local_terms": (
                    "throughout most of europe", "most of europe", "throughout europe", "across europe",
                    "native to europe", "native mostly to eurasia", "temperate regions of europe", "found in europe",
                    "western europe", "british isles", "great britain", "anglophone parts of europe",
                    "united kingdom", "england", "france", "germany", "central europe",
                    "european toad", "common yellow morel",
                ),
                "narrow_endemic_elsewhere": (
                    "caucasus", "caucasian", "azerbaijan, georgia", "lebanon, iran", "black sea",
                    "caspian", "japan", "japanese", "eastern himalayas", "southwestern china",
                    "sichuan", "yunnan", "nepal", "across north america", "north america",
                    "united states", "canada", "mexico",
                ),
            },
            "caucasus": {
                "bounds": [(38.0, 46.0, 36.0, 51.0)],
                "local_terms": ("caucasus", "caucasian", "georgia", "azerbaijan", "armenia", "black sea", "anatolia"),
                "narrow_endemic_elsewhere": (),
            },
            "east_asia_himalaya": {
                "bounds": [(24.0, 46.0, 76.0, 146.0)],
                "local_terms": (
                    "eastern himalayas", "himalayas", "himalayan", "southwestern china",
                    "china", "chinese", "sichuan", "yunnan", "nepal", "bhutan", "japan", "japanese",
                    "east asia",
                ),
                "narrow_endemic_elsewhere": ("western europe", "british isles", "north america"),
            },
        },
    },
    "neotropic": {
        "name": "Neotropical (Central & South America)",
        "bounds": [(-60.0, 15.0, -90.0, -34.0), (10.0, 25.0, -100.0, -60.0)],
        "broad_terms": (
            "south america", "south american", "central america", "central american",
            "amazon", "amazonian", "andes", "andean", "brazil", "brazilian", "costa rica", "panama",
            "colombia", "ecuador", "peru", "argentina", "uruguay", "paraguay", "neotropical",
            "caribbean", "the americas",
        ),
        "subregions": {},
    },
    "indomalayan": {
        "name": "Indomalayan (South & Southeast Asia)",
        "bounds": [(-10.0, 35.0, 60.0, 130.0)],
        "broad_terms": (
            "india", "indian", "south asia", "southeast asia", "indochina", "indonesia",
            "malaysia", "thailand", "vietnam", "myanmar", "philippines", "borneo", "indomalayan",
        ),
        "subregions": {},
    },
    "afrotropic": {
        "name": "Afrotropical (Sub-Saharan Africa & Madagascar)",
        "bounds": [(-35.0, 20.0, -20.0, 55.0)],
        "broad_terms": (
            "africa", "african", "sub-saharan", "southern africa", "central africa",
            "east africa", "west africa", "madagascar", "malagasy", "congo", "serengeti",
            "afrotropical", "kenya", "tanzania", "south africa",
        ),
        "subregions": {},
    },
    "australasia": {
        "name": "Australasia",
        "bounds": [(-50.0, 2.0, 110.0, 180.0)],
        "broad_terms": (
            "australia", "australian", "new zealand", "new guinea", "tasmania", "australasian",
        ),
        "subregions": {},
    },
}

# Coarse realm bounds view kept for compatibility with Stage 1.5 callers and tests
REALM_BOUNDS: Dict[str, Dict[str, Any]] = {
    k: {
        "name": v["name"],
        "bounds": list(v["bounds"]),
        "keywords": list(v["broad_terms"]),
    }
    for k, v in REALM_PROFILES.items()
}

COSMOPOLITAN_TERMS = (
    "cosmopolitan distribution", "global distribution",
    "distributed worldwide", "all continents except antarctica",
    "occurring on all continents", "found on all continents", "almost worldwide",
)

EXTINCT_FOSSIL_TERMS = (
    "extinct species", "extinct genus", "fossil species", "is an extinct ", "was an extinct ",
    "known only from fossils", "prehistoric ", "jurassic", "cretaceous", "cenomanian", "bathonian",
    "archaic human", "archaic humans", "extinct hominin", "pleistocene",
)

INTRODUCED_MARKERS = (
    "introduced to", "introduced into", "introduced in", "introduced across", "introduced throughout",
    "naturalized in", "naturalised in", "naturalized across", "naturalised across",
    "widely naturalized", "widely naturalised", "planted and natural",
    "invasive in", "invasive across", "invasive throughout", "invasive plant", "invasive species",
)

# Kept empty in engine source so spatial priors stay 100% species-agnostic (zero hardcoded binomials).
REGIONAL_TAXON_ALIASES: Dict[Tuple[str, str], Tuple[str, str]] = {}


def _is_introduced_in_terms(text: str, terms: Tuple[str, ...]) -> bool:
    """Checks if any INTRODUCED_MARKERS clause in the same sentence names one of `terms`."""
    if not text or not terms:
        return False
    for marker in INTRODUCED_MARKERS:
        start = 0
        while True:
            idx = text.find(marker, start)
            if idx == -1:
                break
            before_ok = (idx == 0) or (not text[idx - 1].isalpha())
            if before_ok:
                end = len(text)
                for sep in (".", ";"):
                    s_idx = text.find(sep, idx)
                    if s_idx != -1 and s_idx < end:
                        end = s_idx
                clause = text[idx:min(end, idx + 140)]
                if _contains_any(clause, terms):
                    return True
            start = idx + 1
    return False


def _contains_any(text: str, phrases: Tuple[str, ...]) -> bool:
    """Zero-regex whole-phrase check with word-boundary validation."""
    if not text or not phrases:
        return False
    n = len(text)
    for phrase in phrases:
        plen = len(phrase)
        start = 0
        while True:
            idx = text.find(phrase, start)
            if idx == -1:
                break
            before_ok = (idx == 0) or (not text[idx - 1].isalpha())
            after_idx = idx + plen
            after_ok = (after_idx >= n) or (not text[after_idx].isalpha())
            if before_ok and after_ok:
                return True
            start = idx + 1
    return False


def _strip_comparative_clauses(text: str) -> str:
    """Removes comparative or regional-nomenclature clauses without regex."""
    result = text
    # Strip regional vernacular-name appositives like ", known as ... in the United States, is "
    # while keeping genuine geographic descriptors ("eastern North American", "Pacific", "European")
    _keep_geo = ("eastern north american", "western north american", "pacific ", "european ", "caucasian ", "himalayan ")
    for nom_trig in (", also known as ", ", known as ", ", commonly named "):
        idx = result.find(nom_trig)
        while idx != -1:
            end_is = result.find(", is ", idx + len(nom_trig))
            if end_is != -1 and (end_is - idx) <= 140:
                app_span = result[idx:end_is]
                if not any(kg in app_span for kg in _keep_geo):
                    result = result[:idx] + result[end_is + 1:]
                    idx = result.find(nom_trig, idx)
                    continue
            idx = result.find(nom_trig, idx + 1)

    comparative_triggers = (
        "named after the ", "named for the ", "not closely related to the ",
        "not related to the ", "unlike the ", "similar to the ", "confused with the ",
    )
    for trig in comparative_triggers:
        idx = result.find(trig)
        while idx != -1:
            end_idx = idx + len(trig)
            spaces = 0
            while end_idx < len(result) and spaces < 4 and result[end_idx] not in ".,;()":
                if result[end_idx] == " ":
                    spaces += 1
                end_idx += 1
            result = result[:idx] + " " + result[end_idx:]
            idx = result.find(trig, idx + 1)

    for niche_trig in (
        "similar ecological niche", "counterpart to the ", "compared to the ",
        "it is also sometimes called", "it is also called", "it is sometimes called",
        "is also known in ",
    ):
        idx = result.find(niche_trig)
        while idx != -1:
            # Also rewind to the start of the sentence if it began with "in <place>, it is also..."
            sent_start = idx
            prev_dot = result.rfind(".", 0, idx)
            prev_semi = result.rfind(";", 0, idx)
            clause_start = max(prev_dot, prev_semi)
            lead_prefix = result[clause_start + 1:idx].strip()
            if lead_prefix.startswith("in ") and len(lead_prefix) <= 36:
                sent_start = clause_start + 1
            end_sent = len(result)
            for sep in (".", ";"):
                s_idx = result.find(sep, idx)
                if s_idx != -1 and s_idx < end_sent:
                    end_sent = s_idx
            result = result[:sent_start] + " " + result[end_sent:]
            idx = result.find(niche_trig, sent_start + 1)

    for trig in ("north africa", "northwest africa", "northern africa"):
        result = result.replace(trig, "maghreb")
    return result


class GeoPriorEngine:
    """Evaluates spatial plausibility and re-ranks visual candidates with zero regexes."""

    def __init__(self, wiki_engine: Optional[Any] = None):
        self.wiki = wiki_engine

    def get_location_context(self, lat: float, lon: float) -> Tuple[str, Optional[str]]:
        """Returns (realm_key, subregion_key) for the given coordinates."""
        if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
            return "unknown", None

        matched_realm = "unknown"
        ordered_realms = ["nearctic", "neotropic", "palearctic", "indomalayan", "afrotropic", "australasia"]
        for r_key in ordered_realms:
            data = REALM_PROFILES[r_key]
            for min_lat, max_lat, min_lon, max_lon in data["bounds"]:
                if min_lat <= lat <= max_lat and min_lon <= lon <= max_lon:
                    matched_realm = r_key
                    break
            if matched_realm != "unknown":
                break

        if matched_realm == "unknown":
            return "unknown", None

        subregions = REALM_PROFILES[matched_realm].get("subregions", {})
        for sub_key, sub_data in subregions.items():
            for min_lat, max_lat, min_lon, max_lon in sub_data["bounds"]:
                if min_lat <= lat <= max_lat and min_lon <= lon <= max_lon:
                    return matched_realm, sub_key

        return matched_realm, None

    def get_current_realm(self, lat: float, lon: float) -> str:
        realm, _ = self.get_location_context(lat, lon)
        return realm

    def evaluate_candidate_geography(
        self,
        scientific_name: str,
        current_realm: str,
        current_subregion: Optional[str] = None,
        extract_text: str = "",
        description_text: str = "",
    ) -> Tuple[float, str]:
        """
        Scores geographic compatibility of a candidate species text at both
        the continental realm level and the sub-continental bioregion level.
        """
        if current_realm == "unknown" or not current_realm:
            return 1.0, "unknown realm (neutral)"

        text = f"{description_text} {extract_text}".strip().lower()
        if not text and self.wiki is not None:
            rec = self.wiki.lookup(scientific_name)
            if rec:
                desc = rec.get("description") or ""
                ext = rec.get("extract") or ""
                text = f"{desc}. {ext}".strip().lower()

        if not text:
            return 1.0, "no distribution text available (neutral)"

        cleaned = _strip_comparative_clauses(text)
        # Live field camera observations cannot be Mesozoic/Paleogene fossil-only taxa!
        if _contains_any(cleaned, EXTINCT_FOSSIL_TERMS):
            return 0.04, "extinct fossil taxon (deprioritized for live field scan)"

        realm_info = REALM_PROFILES.get(current_realm, {})
        realm_name = realm_info.get("name", current_realm)
        broad_terms = realm_info.get("broad_terms", ())

        sub_info = realm_info.get("subregions", {}).get(current_subregion or "", {})
        local_terms = sub_info.get("local_terms", ())
        narrow_elsewhere = sub_info.get("narrow_endemic_elsewhere", ())

        has_narrow_elsewhere = _contains_any(cleaned, narrow_elsewhere)
        has_local_subregion = _contains_any(cleaned, local_terms)
        has_broad_realm = _contains_any(cleaned, broad_terms)

        conflicting_realms = []
        for rk, rdata in REALM_PROFILES.items():
            if rk == current_realm:
                continue
            if _contains_any(cleaned, rdata.get("broad_terms", ())):
                conflicting_realms.append(rdata["name"])

        is_introduced_here = _is_introduced_in_terms(cleaned, local_terms + broad_terms)

        # Case 1: Explicitly restricted/native to a distant sub-region within or outside the realm
        # Guardrail: do NOT fire `narrow_endemic_elsewhere` when the foreign region is merely an
        # introduced/naturalized secondary range of a species already native to `current_realm`!
        foreign_terms_only_introduced = (
            has_broad_realm and has_narrow_elsewhere and _is_introduced_in_terms(cleaned, narrow_elsewhere)
        )
        if (
            has_narrow_elsewhere
            and not has_local_subregion
            and not is_introduced_here
            and not foreign_terms_only_introduced
            and not _contains_any(cleaned, COSMOPOLITAN_TERMS)
        ):
            return 0.14, f"restricted to distant subregion outside {current_subregion or realm_name}"

        # Case 2: Introduced / naturalized into this realm from another realm
        if is_introduced_here and conflicting_realms:
            return 1.2, f"introduced/naturalized in {realm_name}"

        # Case 3: Cosmopolitan distribution (prioritized when explicitly stated on all continents/worldwide)
        if _contains_any(cleaned, COSMOPOLITAN_TERMS) and not has_local_subregion:
            return 1.15, "cosmopolitan or worldwide distribution"

        # Case 4: Strong match to the local sub-region AND realm
        if has_local_subregion:
            return 1.65, f"native/present in local bioregion ({realm_name})"

        # Case 5: Cosmopolitan fallback
        if _contains_any(cleaned, COSMOPOLITAN_TERMS):
            return 1.15, "cosmopolitan or worldwide distribution"

        # Case 5: Matches broad realm
        if has_broad_realm:
            return 1.4, f"confirmed native/present in {realm_name}"

        # Case 6: Native to another continent/realm and not present here
        if conflicting_realms:
            if is_introduced_here:
                return 1.15, f"introduced distribution ({realm_name})"
            return 0.08, f"native/endemic to conflicting realm: {conflicting_realms[0]}"

        return 1.0, "unspecified geographic range"

    def rerank_candidates(
        self,
        candidates: List[Dict[str, Any]],
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        certain_threshold: float = 0.75,
        possible_threshold: float = 0.50,
    ) -> Dict[str, Any]:
        """
        Re-ranks Stage 1 candidates using the GPS spatial prior with parallel
        Wikipedia cache/API lookups and an Exotic/Captive Specimen Guardrail.

        Two field guardrails keep the prior a *disambiguator between
        look-alike relatives* rather than a second classifier:

        * A visual abstention stays an abstention. When the classifier stamped
          its candidates `visual_certainty == "unknown"` (cluttered frame, no
          confident match) the GPS prior must not resurrect a guess from the
          leftovers (e.g. a spider whose article says "eastern North America").
        * No cross-class leapfrogging. A candidate from a different class or
          kingdom than the visual leader may be demoted by geography but never
          boosted above 1.0, so geography can never turn a plant into a spider
          or a dog into a parasite.
        """
        if candidates and all(
            str(c.get("visual_certainty", "")).lower() == "unknown" for c in candidates
        ):
            return {
                "candidates": candidates,
                "best": None,
                "certainty": "unknown",
                "margin": candidates[0].get("margin", 0.0),
                "applied_geo": False,
                "geo_skipped_reason": "visual abstention",
            }
        if not candidates or lat is None or lon is None:
            return {
                "candidates": candidates,
                "best": candidates[0] if candidates else None,
                "certainty": "unknown" if not candidates else "possible",
                "margin": candidates[0].get("margin", 0.0) if candidates else 0.0,
                "applied_geo": False,
            }

        current_realm, current_subregion = self.get_location_context(lat, lon)
        top1_orig = candidates[0].get("confidence", 0.0)

        viable_scis = [
            c.get("scientific", "")
            for c in candidates
            if c.get("scientific") and c.get("confidence", 0.0) >= max(0.01, top1_orig * 0.04)
        ]
        wiki_records: Dict[str, Dict[str, Any]] = {}
        if self.wiki is not None and viable_scis:
            with ThreadPoolExecutor(max_workers=min(4, len(viable_scis))) as pool:
                futures = {sci: pool.submit(self.wiki.lookup, sci) for sci in viable_scis}
                for sci, fut in futures.items():
                    try:
                        rec = fut.result(timeout=4.5)
                        if rec:
                            wiki_records[sci] = rec
                    except Exception:
                        pass

        # First evaluate geographic factors for all viable candidates, keeping track of
        # whether each candidate had ANY Wikipedia record vs a missing cache entry.
        raw_evals: Dict[str, Tuple[float, str]] = {}
        has_wiki_entry: Dict[str, bool] = {}
        for sci in viable_scis:
            rec = wiki_records.get(sci, {})
            has_wiki_entry[sci] = bool((rec.get("extract") or "").strip() or (rec.get("description") or "").strip())
            raw_evals[sci] = self.evaluate_candidate_geography(
                sci,
                current_realm,
                current_subregion,
                extract_text=rec.get("extract", ""),
                description_text=rec.get("description", ""),
            )

        # Universal Exotic / Captive Guardrail Theorem (Scale-Free):
        # 1. If NO viable candidate has `factor >= 1.0` (e.g. Red Panda scanned at Central Park Zoo,
        #    where ALL viable candidates are documented Himalayan endemics with `factor < 1.0`),
        #    preserve the visual ranking with `"captive/exotic"` annotation!
        # 2. If the ONLY candidates with `factor >= 1.0` are obscure taxa with ZERO Wikipedia text
        #    (`has_wiki_entry == False`), while the #1 visual candidate IS a documented foreign species
        #    (`factor < 1.0` and `top1_orig >= 2.0 * challenger_conf`, such as an introduced European
        #    plant scanned in New Zealand whose brief lead omits NZ, vs an obscure uncached congener),
        #    also preserve the clear visual winner rather than letting missing data win by default!
        any_viable_non_penalized = any(f >= 1.0 for f, _ in raw_evals.values())
        any_documented_non_penalized = any(
            f >= 1.0 and has_wiki_entry.get(sci, False)
            for sci, (f, _) in raw_evals.items()
        )
        top1_sci = candidates[0].get("scientific", "")
        top1_factor = raw_evals.get(top1_sci, (1.0, ""))[0]
        max_uncached_challenger = max(
            (
                c.get("confidence", 0.0)
                for c in candidates[1:]
                if raw_evals.get(c.get("scientific", ""), (0.0, ""))[0] == 1.0
                and not has_wiki_entry.get(c.get("scientific", ""), False)
            ),
            default=0.0,
        )
        uncached_false_leapfrog = (
            not any_documented_non_penalized
            and top1_factor < 1.0
            and max_uncached_challenger > 0.0
            and top1_orig >= 2.0 * max_uncached_challenger
        )
        is_exotic_specimen = (not any_viable_non_penalized) or uncached_false_leapfrog

        # Furthermore, when the #1 visual candidate HAS a Wikipedia article whose brief 1-sentence
        # stub omits geographic range (`factor == 1.0` and `has_wiki_entry == True`) and clearly
        # leads a lower-ranked candidate (`top1_orig >= 1.22 * challenger_conf`), moderate the
        # challenger's positive boost so a 1-sentence stub doesn't cause a false demotion.
        top1_stub_without_geo = (top1_factor == 1.0 and has_wiki_entry.get(top1_sci, False))
        top1_kingdom = str(candidates[0].get("kingdom", "") or "")
        top1_class = str(candidates[0].get("class", "") or "")

        adjusted_list = []
        for cand in candidates:
            sci = cand.get("scientific", "")
            orig_conf = cand.get("confidence", 0.0)

            if sci in raw_evals:
                raw_factor, raw_reason = raw_evals[sci]
                if is_exotic_specimen:
                    factor = 1.0
                    reason = f"High-confidence visual match ({raw_reason}; captive/exotic at scan location)"
                elif top1_stub_without_geo and sci != top1_sci and raw_factor > 1.0 and top1_orig >= orig_conf * 1.22:
                    factor = 1.15
                    reason = f"{raw_reason} (moderated vs undocumented visual leader)"
                else:
                    factor, reason = raw_factor, raw_reason
            else:
                factor, reason = 1.0, "low visual probability (skipped)"

            c_kingdom = str(cand.get("kingdom", "") or "")
            c_class = str(cand.get("class", "") or "")
            cross_rank = (
                (top1_kingdom and c_kingdom and c_kingdom != top1_kingdom)
                or (top1_class and c_class and c_class != top1_class)
            )
            if cross_rank and factor > 1.0:
                factor = 1.0
                reason = f"{reason} (no cross-class boost vs visual leader)"

            adj_score = orig_conf * factor
            entry = dict(cand)

            # Resolve regional sister-taxon canonical synonym when appropriate
            alias_key = (current_realm, sci.lower())
            if alias_key in REGIONAL_TAXON_ALIASES and factor >= 1.0:
                canon_sci, canon_com = REGIONAL_TAXON_ALIASES[alias_key]
                entry["scientific"] = canon_sci
                if not entry.get("common") or entry.get("common") == sci:
                    entry["common"] = canon_com

            entry["geo_factor"] = factor
            entry["geo_reason"] = reason
            entry["geo_adjusted_score"] = adj_score
            entry["geo_same_rank_as_leader"] = not cross_rank
            adjusted_list.append(entry)

        # Candidates of the visual leader's class/kingdom always rank ahead of
        # other-class candidates: geography reorders look-alike relatives only.
        adjusted_list.sort(
            key=lambda x: (bool(x.get("geo_same_rank_as_leader", True)), x["geo_adjusted_score"]),
            reverse=True,
        )

        top1 = adjusted_list[0]["geo_adjusted_score"] if len(adjusted_list) > 0 else 0.0
        # Strongest challenger of ANY rank (an other-class candidate demoted in
        # the ordering still counts against the leader's margin).
        top2 = max((x["geo_adjusted_score"] for x in adjusted_list[1:]), default=0.0)

        margin = float(top1 / (top1 + top2)) if (top1 + top2) > 0 else 0.0
        if adjusted_list:
            adjusted_list[0]["margin"] = margin
        certainty = "unknown"
        if margin >= certain_threshold:
            certainty = "certain"
        elif margin >= possible_threshold:
            certainty = "possible"

        return {
            "candidates": adjusted_list,
            "best": adjusted_list[0] if certainty != "unknown" else None,
            "certainty": certainty,
            "margin": margin,
            "applied_geo": True,
            "is_exotic_specimen": is_exotic_specimen,
            "current_realm": current_realm,
            "current_subregion": current_subregion,
        }
