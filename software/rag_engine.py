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
Field-card and offline RAG engine for GemmaDex.

Queries two local JSON sources to ground Gemma 4 responses:
- software/knowledge_base/field_cards.json: project-authored taxon reference
  cards (schema.org Taxon-style JSON) with toxicity and safety notes. These
  cards have NOT been expert-reviewed; see knowledge_base/README.md.
- third_party/project_nomad/collections/*.json: Project NOMAD reference
  collections (Apache-2.0), general information only, not medical advice.
"""

import json
import re
from pathlib import Path
from typing import Dict, Any, List, Optional

import config

DEFAULT_DB_FILE = config.FIELD_CARDS_FILE
NOMAD_DIR = config.NOMAD_DIR

class FieldCardRagEngine:
    def __init__(self, kb_path: Optional[str] = None, nomad_dir: Optional[str] = None):
        self.kb_path = Path(kb_path) if kb_path else DEFAULT_DB_FILE
        self.nomad_dir = Path(nomad_dir) if nomad_dir else NOMAD_DIR
        self.kb: Dict[str, Dict[str, Any]] = {}
        self.nomad_remedies: List[Dict[str, Any]] = []
        self._load_or_create_kb()
        self._load_nomad_collections()

    def _load_or_create_kb(self):
        """Loads the field cards (JSON object keyed by lower-case scientific name)."""
        if self.kb_path.exists():
            try:
                with open(self.kb_path, "r", encoding="utf-8") as f:
                    self.kb = json.load(f)
                self.kb.pop("_about", None)
                print(f"📚 Loaded {len(self.kb)} field cards into local RAG.")
                return
            except Exception as e:
                print(f"⚠️ Failed to parse {self.kb_path}: {e}")
        else:
            print(f"⚠️ Field cards not found at {self.kb_path}; card grounding disabled.")
        self.kb = {}

    def save_kb(self):
        self.kb_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.kb_path, "w", encoding="utf-8") as f:
            json.dump(self.kb, f, indent=2, ensure_ascii=False)

    def _load_nomad_collections(self):
        """Loads Project NOMAD natural & home remedies collections."""
        if not self.nomad_dir.exists():
            return
        
        for json_name in ["natural_remedies.json", "home_remedies.json"]:
            path = self.nomad_dir / json_name
            if path.exists():
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        remedies = data.get("remedies", [])
                        self.nomad_remedies.extend(remedies)
                except Exception as e:
                    print(f"⚠️ Failed to parse Project NOMAD file {path}: {e}")
        
        if self.nomad_remedies:
            print(f"🏕️ Loaded {len(self.nomad_remedies)} Project NOMAD remedies into offline RAG.")

    def search_nomad(self, query: str, limit: int = 3) -> List[Dict[str, Any]]:
        """Searches Project NOMAD remedies for matching herbs, remedies, and conditions."""
        q = (query or "").lower().strip()
        if not q:
            return []
        matches = []
        for r in self.nomad_remedies:
            name = r.get("name", "").lower()
            slug = r.get("slug", "").lower()
            commons = [c.lower() for c in r.get("commonNames", [])]
            conditions = [c.lower() for c in r.get("conditions", [])]
            uses = r.get("uses", "").lower()

            score = 0
            if q in name or q in slug:
                score += 10
            elif any(q in c for c in commons):
                score += 8
            elif any(q in cond for cond in conditions):
                score += 5
            elif q in uses:
                score += 3
            
            if score > 0:
                matches.append((score, r))

        # Natural-language question fallback (e.g. "How do I use aloe for burns?")
        if not matches and " " in q:
            stopwords = {
                "what", "when", "where", "which", "with", "from", "that", "this",
                "have", "does", "used", "using", "about", "safe", "make", "good",
                "treat", "help", "into", "your", "them", "they", "some", "more",
            }
            tokens = [
                t.strip(".,?!:;\"'()[]")
                for t in q.split()
            ]
            tokens = [t for t in tokens if len(t) >= 4 and t not in stopwords]
            for r in self.nomad_remedies:
                name = r.get("name", "").lower()
                slug = r.get("slug", "").lower()
                commons = [c.lower() for c in r.get("commonNames", [])]
                conditions = [c.lower() for c in r.get("conditions", [])]
                uses = r.get("uses", "").lower()
                score = 0
                for tok in tokens:
                    if tok in name or tok in slug or any(tok in c for c in commons):
                        score += 6
                    elif any(tok in cond for cond in conditions):
                        score += 4
                    elif tok in uses:
                        score += 1
                if score > 0:
                    matches.append((score, r))

        matches.sort(key=lambda x: x[0], reverse=True)
        return [r for _, r in matches[:limit]]

    @staticmethod
    def _singularize_tokens(text: str) -> str:
        out = []
        for w in text.split():
            if len(w) >= 6 and w.endswith("ies"):
                out.append(w[:-3] + "y")
            elif len(w) >= 6 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
                out.append(w[:-1])
            else:
                out.append(w)
        return " ".join(out)

    def query_species(self, query: str) -> Optional[Dict[str, Any]]:
        """Finds matching field card by scientific or common name without false partial-word collisions."""
        q = " ".join((query or "").lower().strip().split())
        if not q:
            return None
        if q in self.kb:
            return self.kb[q]

        q_clean = re.sub(r"[^a-z0-9\s-]", " ", q)
        q_sing = self._singularize_tokens(q_clean)
        q_pad = f" { ' '.join(q_clean.split()) } {q_sing} "

        best_card = None
        best_len = 0
        for key, card in self.kb.items():
            com_l = " ".join(re.sub(r"[^a-z0-9\s-]", " ", card.get("commonName", "").lower()).split())
            sci_l = " ".join(re.sub(r"[^a-z0-9\s-]", " ", card.get("scientificName", "").lower()).split())
            key_l = " ".join(re.sub(r"[^a-z0-9\s-]", " ", key.lower()).split())

            # 1) Exact match on common or scientific name
            if q == com_l or q == sci_l or q == key_l:
                return card

            # 2) Whole-phrase match inside a natural-language question (prefer longest specific match, e.g. "poison ivy" > "ivy")
            for cand_phrase in (sci_l, com_l, key_l):
                if len(cand_phrase) >= 4 and f" {cand_phrase} " in q_pad:
                    if len(cand_phrase) > best_len:
                        best_len = len(cand_phrase)
                        best_card = card

        if best_card is not None:
            return best_card

        # 3) Multi-word query contained as whole words inside scientific/common name (e.g. "red oak" or "cardinalis")
        if len(q) >= 5:
            for key, card in self.kb.items():
                com_pad = f" {card.get('commonName', '').lower()} "
                sci_pad = f" {card.get('scientificName', '').lower()} "
                if f" {q} " in sci_pad or (len(q.split()) >= 2 and f" {q} " in com_pad):
                    return card

        # 4) Parenthetical folk alias inside safety / foragingNote (e.g. "(Jewelweed)" on Impatiens capensis)
        if len(q) >= 5:
            q_tok = re.escape(q)
            alias_pat = re.compile(rf"\(\s*{q_tok}\s*\)", re.IGNORECASE)
            for card in self.kb.values():
                blob = f"{card.get('safety', '')} {card.get('foragingNote', '')}"
                if alias_pat.search(blob):
                    return card

        return None

    def query_species_all(self, query: str, limit: int = 3) -> List[Dict[str, Any]]:
        """Returns up to `limit` matching field card mentioned in a natural-language question (e.g. comparison queries)."""
        q = " ".join((query or "").lower().strip().split())
        if not q:
            return []
        q_clean = re.sub(r"[^a-z0-9\s-]", " ", q)
        q_sing = self._singularize_tokens(q_clean)
        q_pad = f" {' '.join(q_clean.split())} {q_sing} "

        scored = []
        seen_sci = set()
        for key, card in self.kb.items():
            sci_raw = card.get("scientificName", key)
            com_l = " ".join(re.sub(r"[^a-z0-9\s-]", " ", card.get("commonName", "").lower()).split())
            sci_l = " ".join(re.sub(r"[^a-z0-9\s-]", " ", sci_raw.lower()).split())
            key_l = " ".join(re.sub(r"[^a-z0-9\s-]", " ", key.lower()).split())
            best_phrase_len = 0
            for cand_phrase in (sci_l, com_l, key_l):
                if len(cand_phrase) >= 4 and f" {cand_phrase} " in q_pad:
                    best_phrase_len = max(best_phrase_len, len(cand_phrase))
            if best_phrase_len == 0:
                # Check genus / specific distinctive word match (>= 6 chars, e.g. "ginkgo", "pokeweed", "hemlock", "dandelions")
                # OR parenthetical folk alias in safety/foragingNote (e.g. "(Jewelweed)")
                folk_blob = f"{card.get('safety', '')} {card.get('foragingNote', '')}".lower()
                for tok in (q_clean + " " + q_sing).split():
                    if len(tok) >= 6 and tok not in {"common", "eastern", "western", "american", "northern", "southern", "spotted", "yellow", "golden", "poison", "japanese"}:
                        if f" {tok} " in f" {com_l} " or f" {tok} " in f" {sci_l} " or f"({tok})" in folk_blob:
                            best_phrase_len = max(best_phrase_len, len(tok))
            if best_phrase_len > 0 and sci_raw.lower() not in seen_sci:
                seen_sci.add(sci_raw.lower())
                scored.append((best_phrase_len, card))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [c for _, c in scored[:limit]]

    def format_rag_context(self, query_or_species: str) -> str:
        """Formats grounding prompt block for Gemma 4 using field cards and Project NOMAD."""
        context_blocks = []
        
        # 1. Field card
        card = self.query_species(query_or_species)
        if card:
            lines = [
                f"[RAG KNOWLEDGE: {card.get('commonName')} ({card.get('scientificName')})]",
                f"Family: {card.get('family', 'Unknown')} | Status: {card.get('ecologicalStatus')}",
                f"Safety & Toxicity: {card.get('safety', 'Safe')} (Toxicity: {card.get('toxicity', 'None')})",
                f"Foraging Note: {card.get('foragingNote', 'N/A')}",
                f"Survival Lore: {card.get('survivalLore', 'N/A')}"
            ]
            if card.get("vocalTraits"):
                lines.append(f"Vocal Signature: {card.get('vocalTraits')}")
            context_blocks.append("\n".join(lines))

        # 2. Project NOMAD Survival & Natural Remedies
        nomad_hits = self.search_nomad(query_or_species, limit=2)
        if nomad_hits:
            for hit in nomad_hits:
                nomad_lines = [
                    f"[PROJECT NOMAD SURVIVAL INTEL: {hit.get('name')}]",
                    f"Uses: {hit.get('uses', 'N/A')}",
                    f"Administration: {hit.get('how', 'N/A')}",
                    f"Caution: {hit.get('cautions', 'None')}"
                ]
                context_blocks.append("\n".join(nomad_lines))

        return "\n\n".join(context_blocks)

    def format_biome_rag_context(self, biome: str = "", category_hint: Optional[str] = None) -> str:
        """Compiles regional field marks and Project NOMAD survival lore for all known taxa in the region."""
        blocks = []
        blocks.append(f"[REGIONAL FIELD MARKS & HABITAT GROUNDING: {biome or 'Local Ecosystem'}]")
        
        for key, card in self.kb.items():
            cat = card.get("category", "")
            if category_hint and cat.lower() != category_hint.lower():
                continue
            common = card.get("commonName")
            sci = card.get("scientificName")
            safety = card.get("safety", "")
            lore = card.get("survivalLore", "")
            traits = card.get("diagnosticTraits") or card.get("vocalTraits") or ""
            
            entry = f"- {common} ({sci}) [{cat}]: {safety} {lore}"
            if traits:
                entry += f" Marks: {traits}"
            blocks.append(entry)
            
        return "\n".join(blocks)

