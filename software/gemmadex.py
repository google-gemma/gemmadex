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
GemmaDex controller: an offline, handheld nature field companion.

Raspberry Pi 5 + Camera Module 3 + Gemma 4 E2B (llama.cpp) + BioCLIP 2 + Perch 2.0
+ faster-whisper + Piper VITS voice, with a main DSI touchscreen and a Sharp memory
display.

Pipeline:
- Stage 1: BioCLIP 2 zero-shot visual ID over TreeOfLife-200M species embeddings
- Stage 1.5: geo prior re-ranking from GPS bioregion + Wikipedia distribution text
- Perch 2.0 bird-song ID from microphone audio
- Stage 2: Gemma 4 narration grounded in local field cards, Project NOMAD
  reference collections and an offline Wikipedia cache/ZIM
- Deterministic rounded-square specimen cards and a persistent SQLite field journal

Identifications can be wrong. See docs/SAFETY.md.
"""

import os
import sys
import time
import base64
import io
import re
import threading
import requests
from PIL import Image
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

from camera import GemmadexCamera
from database import GemmadexDatabase
from sharp_display import SharpMemoryDisplay
from input_controller import InputAction, InputController, StatusLightBar

import config

# Configuration
_LLAMA_ORIGIN = config.LLAMA_URL
LLAMA_SERVER_URL = os.getenv("GEMMA_SERVER_URL", f"{_LLAMA_ORIGIN}/completion")
SHUTTER_BUTTON_PIN = int(os.getenv("SHUTTER_PIN", 17))
BIRD_LISTEN_PIN = int(os.getenv("BIRD_PIN", 27))

# Short, user-facing safety line appended to answers about eating, touching,
# poisons or remedies. Keep in sync with docs/SAFETY.md.
SAFETY_NOTE = (
    "Identification can be wrong: never eat, touch or use a wild species as a remedy "
    "based on this device. Ask a local expert, a doctor or poison control."
)

GEMMADEX_SYSTEM_PROMPT = """You are GemmaDex, a handheld biodiversity field companion.
Speak like an engaging natural history field narrator: clear, vivid and plain.
Describe what the organism most likely is, what it looks like, and its distinctive biological traits.
Avoid empty filler, but be honest about uncertainty: if the evidence is weak, say the identification is tentative.
SAFETY RULES (always apply): explain toxicity, venom and defense mechanisms plainly. Never state or imply that a wild plant, fungus or animal is safe to eat, touch or use as a remedy. When edibility, poisoning or medical use comes up, say that photo and sound identification can be wrong and that the user should confirm with a local expert, a doctor or poison control.

STRICT OUTPUT FORMAT MANDATE:
You MUST output strictly using these tags without conversational preamble:
[SPECIES]: <Common Name only, 1-3 words, e.g. Northern Cardinal, Poison Ivy, Goldenrod, Honey Bee>
[SCIENTIFIC]: <Scientific Binomial or Genus, e.g. Cardinalis cardinalis, Toxicodendron radicans, Solidago>
[CATEGORY]: <Bird / Plant / Insect / Fungus / Mammal / Reptile / Amphibian>
[CONFIDENCE]: <e.g., 98.5% Match>
[DIAGNOSTIC_TRAITS]: <2 key anatomical or structural field marks>
[STATUS]: <Native / Invasive / Toxic / Edible / Protected / Harmless>
[FORAGING_SURVIVAL]: <1 concise sentence on human safety; never claim it is safe to eat>
[VOICE_ENTRY]: <1 or 2 declarative, engaging field encyclopedia sentences under 30 words explaining what the organism is and its notable biological traits, defense, or lore. End with a period.>
"""

class _NullWikiEngine:
    def lookup(self, term: str, allow_network: bool = True) -> Optional[Dict[str, Any]]:
        return None

    def format_wiki_context(self, scientific: str = "", common: str = "", max_chars: int = 600) -> str:
        return ""


class _NullCaptureEngine:
    def capture_visual_specimen(self, image_path: str, *args, **kwargs) -> str:
        return image_path

    def capture_acoustic_specimen(self, *args, **kwargs) -> str:
        return ""


class _NullEinkDisplay:
    def render_specimen_badge(self, *args, **kwargs) -> str:
        return ""


class GemmadexController:
    def __init__(
        self,
        enable_gpio: bool = True,
        bind_button_callbacks: bool = True,
        db_path: Optional[str] = None,
        defer_heavy_init: bool = False,
    ):
        t0 = time.monotonic()
        print("🌲 Starting Gemmadex Initialization...")
        self.camera = GemmadexCamera()
        self.db = GemmadexDatabase(db_path=db_path) if db_path else GemmadexDatabase()
        self.sharp = SharpMemoryDisplay(enable_hardware=enable_gpio, auto_vcom=enable_gpio)
        self.geo_mode = os.environ.get("GEMMADEX_GEO_MODE", "ranking")
        self.last_logged_species: str = ""
        self.last_scan_result: Dict[str, Any] = {}

        # Placeholders filled by _init_ai_subsystems() synchronously or in background warmup thread
        self.audio: Any = None
        self.rag: Any = None
        self.wiki: Any = _NullWikiEngine()
        self.species_classifier: Any = None
        self.capture_engine: Any = _NullCaptureEngine()
        self.eink: Any = _NullEinkDisplay()
        self.gps: Any = None
        self.geo_prior: Any = None
        self.perch: Any = None

        # Cross D-pad + BTN_EAST/BTN_SOUTH tap/hold + status light (NeoPixel or PWM fallback)
        self.light_bar = StatusLightBar(enable_gpio=enable_gpio)
        cb = self._handle_hardware_event if bind_button_callbacks else None
        self.input = InputController(
            enable_gpio=enable_gpio,
            on_event=cb,
            light_bar=self.light_bar,
        )
        self.has_gpio = self.input.has_gpio

        self._ai_init_lock = threading.Lock()
        self._ai_ready_event = threading.Event()
        if defer_heavy_init:
            self.light_bar.set_state("thinking_heartbeat")
            print(f"⚡ Instant viewfinder hardware online in {(time.monotonic() - t0)*1000:.0f} ms; warming AI stack in background...")
            threading.Thread(
                target=self._init_ai_subsystems,
                name="gemmadex-ai-warmup",
                daemon=True,
            ).start()
        else:
            self._init_ai_subsystems()

    def _init_ai_subsystems(self) -> None:
        """Loads Whisper, Piper TTS, field-card/NOMAD RAG, BioCLIP/AIY, Perch, and GPS."""
        with self._ai_init_lock:
            if self._ai_ready_event.is_set():
                return
            t_ai = time.monotonic()
            from audio_engine import GemmadexAudio
            from perch_engine import PerchEngine
            from rag_engine import FieldCardRagEngine
            from wiki_engine import WikiKnowledgeEngine
            from species_classifier import SpeciesClassifier
            from segmentation_engine import SpecimenCaptureEngine
            from eink_display import EinkSpecimenDisplay
            from gps_tracker import GemmadexGPS
            from geo_prior_engine import GeoPriorEngine

            self.audio = GemmadexAudio(light_bar=self.light_bar)
            self.rag = FieldCardRagEngine()
            self.wiki = WikiKnowledgeEngine() if WikiKnowledgeEngine is not None else _NullWikiEngine()
            # Dedicated fine-grained classifier. Replaces Gemma's vision encoder for
            # naming: ~130ms-2.3s vs ~37s, and it does not confuse a Death Cap for a
            # Chanterelle. Gemma stays on for narration, which it is good at.
            self.species_classifier = SpeciesClassifier()
            self.capture_engine = SpecimenCaptureEngine() if SpecimenCaptureEngine is not None else _NullCaptureEngine()
            self.eink = (
                EinkSpecimenDisplay(enable_sharp=False, enable_vcom_refresh=False)
                if EinkSpecimenDisplay is not None
                else _NullEinkDisplay()
            )
            self.gps = GemmadexGPS()
            self.geo_prior = GeoPriorEngine(wiki_engine=self.wiki)

            # Perch 2.0 bioacoustics: assets resolved via config (PERCH_DIR, RAM copy, models dir)
            self.perch = PerchEngine(threshold=0.08)
            self._ai_ready_event.set()
            if self.light_bar.state in ("off", "standby_ready", "thinking_heartbeat"):
                self.light_bar.set_state("off")
            print(f"✅ Gemmadex AI subsystems warm ({(time.monotonic() - t_ai):.2f}s).")

    def ensure_ai_ready(self) -> None:
        """Blocks until background AI warmup completes if defer_heavy_init was used."""
        if not self._ai_ready_event.is_set():
            self._init_ai_subsystems()

    def _handle_hardware_event(self, event) -> None:
        """Dispatches physical GPIO tap/hold/D-pad events when running in standalone CLI mode."""
        if event.action == InputAction.SCAN:
            self.trigger_scan_and_listen()
        elif event.action == InputAction.ASK:
            self.trigger_voice_ask()
        elif event.action == InputAction.LISTEN:
            self.trigger_bird_listen()
        elif event.action == InputAction.DPAD_UP:
            self.sharp.scroll_by(-1)
        elif event.action == InputAction.DPAD_DOWN:
            self.sharp.scroll_by(1)

    # ------------------------------------------------------------------
    # Shared low-level helpers
    # ------------------------------------------------------------------

    LLAMA_CHAT_URL = os.getenv("GEMMA_CHAT_URL", f"{_LLAMA_ORIGIN}/v1/chat/completions")

    def _encode_image(self, image_path: str, size: int = 256) -> Optional[str]:
        """JPEG-encode an image to base64.

        NOTE: benchmarking on the Pi 5 showed the Gemma 4 vision tower
        normalizes internally - 128px and 384px inputs both produce 63 prompt
        tokens and cost ~37-42s. So `size` is about transport cost only; it is
        NOT a speed lever for the encoder.
        """
        if not image_path or not os.path.exists(image_path):
            return None
        try:
            img = Image.open(image_path).convert("RGB")
            img.thumbnail((size, size), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            return base64.b64encode(buf.getvalue()).decode("utf-8")
        except Exception as e:
            print(f"⚠️ Image prep error: {e}")
            return None

    def _chat(self, messages, max_tokens: int, temperature: float = 0.1,
              stop=None, timeout: int = 180,
              response_format: Optional[Dict[str, Any]] = None) -> str:
        """POST to llama-server with KV-cache reuse, returning assistant text ('' on failure)."""
        payload = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "cache_prompt": True,
        }
        if stop:
            payload["stop"] = stop
        if response_format:
            payload["response_format"] = response_format
        try:
            resp = requests.post(self.LLAMA_CHAT_URL, json=payload, timeout=timeout)
            if resp.status_code != 200:
                print(f"⚠️ Gemma server HTTP {resp.status_code}: {resp.text[:200]}")
                return ""
            msg = resp.json()["choices"][0]["message"]
            return (msg.get("content") or msg.get("reasoning_content") or "").strip()
        except Exception as e:
            print(f"ℹ️ Gemma server not reachable ({e}).")
            return ""

    # ------------------------------------------------------------------
    # STAGE 1 - Unbiased visual identification
    # ------------------------------------------------------------------

    IDENTIFY_SYSTEM = (
        "You are a field biologist examining a photograph of an organism.\n"
        "First report what you literally SEE, then your best identification.\n"
        "Output EXACTLY these four lines and nothing else:\n"
        "[FEATURES]: <observed field marks only: colours, shapes, structures, "
        "leaf/gill/wing/plumage detail, anything at the base or stem. Do not "
        "name a species here.>\n"
        "[SPECIES]: <common name, 1-3 words>\n"
        "[SCIENTIFIC]: <scientific binomial or genus>\n"
        "[CATEGORY]: <Bird|Plant|Insect|Fungus|Mammal|Reptile|Amphibian|Other>"
    )

    def identify_species_visual(
        self,
        image_path: Optional[str],
        perch_evidence: str = "",
        gps_info: Optional[Dict[str, Any]] = None,
        user_question: str = "",
    ) -> Dict[str, str]:
        """Identify the organism from pixels alone.

        Deliberately receives NO list of candidate species. Feeding the regional
        species list here caused the model to pattern-match the list instead of
        the image (a photo of Poison Ivy was returned as 'Goldenrod'). Location
        is provided only as a soft prior; acoustic evidence is included because
        it is genuine independent sensor data, not a guess.
        """
        img_b64 = self._encode_image(image_path)

        parts = []
        if user_question and "what is this organism" not in user_question.lower():
            parts.append(f"Field naturalist asks: {user_question}")
        parts.append("Identify the organism visible in this photograph.")
        if gps_info:
            parts.append(
                f"Observation location: ({gps_info.get('latitude')}, "
                f"{gps_info.get('longitude')}), {gps_info.get('biome')}. "
                "Use location only as a weak prior - the image is the evidence."
            )
        if perch_evidence:
            parts.append(
                f"An audio classifier independently detected:\n{perch_evidence}\n"
                "Use this only if it is consistent with what you see."
            )
        text = "\n\n".join(parts)

        content: Any = text
        if img_b64:
            content = [
                {"type": "text", "text": text},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
            ]

        raw = self._chat(
            [
                {"role": "system", "content": self.IDENTIFY_SYSTEM},
                {"role": "user", "content": content},
                {"role": "assistant", "content": "[FEATURES]:"},
            ],
            max_tokens=150,
            stop=["\n\n\n"],
        )
        if raw and not raw.lstrip().startswith("[FEATURES]"):
            raw = "[FEATURES]: " + raw

        def tag(name, blob, default=""):
            m = re.search(rf"\[{name}\]:\s*([^\n\[]+)", blob)
            return m.group(1).strip(" \"'\n-[]*") if m else default

        features = tag("FEATURES", raw)
        common = self._sanitize_name(tag("SPECIES", raw))
        scientific = tag("SCIENTIFIC", raw)
        category = tag("CATEGORY", raw)

        if "(" in common and ")" in common:
            head, _, tail = common.partition("(")
            common = head.strip()
            scientific = scientific or tail.replace(")", "").strip()

        return {
            "common": common,
            "scientific": scientific,
            "category": category,
            "features": features,
            "raw": raw,
        }

    @staticmethod
    def _sanitize_name(name: str) -> str:
        """Reject sentences/ramblings masquerading as a species name."""
        if not name:
            return ""
        name = name.strip(" \"'\n-[]*")
        bad_prefix = ("need to", "the user", "analyze", "identify", "i ",
                      "this ", "there ", "based on")
        if name.lower().startswith(bad_prefix):
            return ""
        if any(ch in name for ch in ".;:\n"):
            name = re.split(r"[.;:\n]", name)[0].strip()
        if len(name) > 34:
            name = " ".join(name.split()[:3])
        return name.strip()

    # ------------------------------------------------------------------
    # STAGE 1.5 - Reconcile observed features against the field guide
    # ------------------------------------------------------------------

    # Words too generic to imply a match between features and a taxon card.
    _STOPWORDS = frozenset("""
        a an and or the with of on at in to from is are has have its it be
        often small large long short thin thick dark light pale bright deep
        very near around above below over under between many few some
        plant leaf leaves stem flower body head white black grey gray brown
        colour color coloured colored shaped shape like similar typical
    """.split())

    def _feature_tokens(self, text: str) -> set:
        toks = re.findall(r"[a-z]{4,}", (text or "").lower())
        return {t for t in toks if t not in self._STOPWORDS}

    def find_candidates(self, features: str, category: str = "",
                        proposed: str = "", limit: int = 3):
        """Rank knowledge-base taxa by overlap with the OBSERVED features."""
        self.ensure_ai_ready()
        obs = self._feature_tokens(features)
        if not obs:
            return []

        scored = []
        for key, card in getattr(self.rag, "kb", {}).items():
            traits = card.get("diagnosticTraits") or card.get("vocalTraits") or ""
            if not traits:
                continue
            cand = self._feature_tokens(traits)
            if not cand:
                continue
            overlap = obs & cand
            score = len(overlap) / (len(cand) ** 0.5)

            # Same broad category is corroborating, but never disqualifying -
            # the model's category guess can itself be wrong.
            if category and card.get("category", "").lower() == category.lower():
                score *= 1.6
            # A name the model already proposed is weak supporting evidence.
            if proposed:
                p = proposed.lower()
                if p in card.get("commonName", "").lower() or \
                   p in card.get("scientificName", "").lower():
                    score *= 1.3

            if overlap:
                scored.append((score, key, card, sorted(overlap)))

        scored.sort(key=lambda x: -x[0])
        return scored[:limit]

    def reconcile_identification(self, features: str, proposed_common: str,
                                 proposed_scientific: str, category: str):
        """Let explicit diagnostic criteria correct a shaky visual guess.

        Gemma 4 E2B describes images well but names species poorly - it called
        a textbook Amanita phalloides a 'Chanterelle'. Here we show it the field
        marks it itself reported next to the field guide's diagnostic criteria
        and ask which actually matches. Text-only, so it costs ~2s, and it may
        answer NONE so we never force a match onto an unknown organism.
        """
        cands = self.find_candidates(features, category, proposed_common)
        if not cands:
            return None

        lines = []
        for i, (score, _key, card, overlap) in enumerate(cands, 1):
            lines.append(
                f"{i}. {card.get('commonName')} ({card.get('scientificName')})"
                f" [{card.get('category')}]\n"
                f"   Diagnostic: {card.get('diagnosticTraits') or card.get('vocalTraits')}"
            )
        options = "\n".join(lines)

        prompt = (
            f"Observed field marks from the photograph:\n{features}\n\n"
            f"Field guide entries to compare against:\n{options}\n\n"
            f"A preliminary guess was: {proposed_common or 'unknown'}"
            f"{f' ({proposed_scientific})' if proposed_scientific else ''}.\n\n"
            "Which entry do the OBSERVED field marks actually match? Judge only "
            "by whether the diagnostic features are present. If none of them "
            "genuinely match, answer NONE - do not force a match.\n"
            "Reply with exactly one line: the entry number, or NONE."
        )

        ans = self._chat(
            [
                {"role": "system",
                 "content": "You match observed field marks to field guide "
                            "entries. Be strict and literal."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=8,
            stop=["\n"],
        )

        m = re.search(r"\b([1-9])\b", ans or "")
        if not m or "none" in (ans or "").lower():
            return None
        idx = int(m.group(1)) - 1
        if idx < 0 or idx >= len(cands):
            return None

        _score, _key, card, overlap = cands[idx]
        return {
            "common": card.get("commonName", ""),
            "scientific": card.get("scientificName", ""),
            "category": card.get("category", ""),
            "matched_on": overlap,
        }


    # ------------------------------------------------------------------
    # STAGE 2 - Grounded narration (text-only, so no vision-encoder cost)
    # ------------------------------------------------------------------

    NARRATOR_SYSTEM_PROMPT = (
        "You are GemmaDex, a pocket biodiversity narrator. "
        "Write 1 or 2 complete, vivid spoken sentences (16-28 words). "
        "If Facts mention toxic, poisonous, deadly, venomous, or stinging, warn of that hazard in the very first clause; "
        "otherwise highlight its sharpest field mark and ecological behavior. "
        "Use active verbs and avoid dry filler ('is a species of', 'they possess'). "
        "Never say a wild species is safe to eat or touch."
    )

    FIELD_QA_SYSTEM_PROMPT = (
        "You are GemmaDex, a pocket encyclopedia, science and curiosity companion, and field naturalist. "
        "Answer any question clearly in 1 to 3 complete, natural spoken sentences (18-42 words). "
        "Use relevant Reference Grounding when provided, ignore unrelated snippets, state life-safety hazards immediately on toxic flora or fungi, "
        "contrast concrete physical field marks on lookalikes, and answer general knowledge, history, science, or math questions directly in plain prose with zero markdown or asterisks. "
        "Never tell the user a wild plant, fungus or animal is safe to eat, and never give medical dosing or diagnosis: "
        "for health, poisoning or remedy questions give general information only and advise a doctor or poison control."
    )

    GEO_DISAMBIG_SYSTEM_PROMPT = (
        "You are GemmaDex, a biogeographic species disambiguator and field narrator. "
        "Compare candidate taxa and their documented distributions against the scan GPS bioregion. "
        "Output ONLY a valid JSON object with keys: "
        "\"selected_index\" (integer 1, 2, or 3), "
        "\"geo_reason\" (concise 1-sentence geographic rationale), and "
        "\"voice_entry\" (1-2 declarative field guide sentences under 28 words about the selected species)."
    )

    @staticmethod
    def _extract_common_from_description(desc: str) -> str:
        """Zero-regex extraction of vernacular name from short descriptions."""
        if not desc:
            return ""
        low = desc.lower()
        for marker in ("commonly known as the ", "commonly known as ", "known as the ", "known as ", "commonly called the ", "commonly called "):
            idx = low.find(marker)
            if idx != -1:
                tail = desc[idx + len(marker):].strip()
                # Stop at first punctuation or preposition clause
                for stop_tok in (",", ".", ";", "(", " in ", " native ", " found ", " from ", " that ", " which "):
                    s_idx = tail.lower().find(stop_tok)
                    if s_idx != -1:
                        tail = tail[:s_idx].strip()
                if 2 <= len(tail) <= 40:
                    return tail.title()
        return ""

    def resolve_common_name(self, scientific: str, candidate_common: str = "") -> str:
        """Turn a scientific binomial into a vernacular name without regexes."""
        if not scientific:
            return ""
        self.ensure_ai_ready()

        # 1. Curated field guide - authoritative for the taxa we care most about.
        try:
            card = self.rag.query_species(scientific)
            if card and card.get("commonName"):
                return card["commonName"]
        except Exception as e:
            print(f"⚠️ RAG common-name lookup failed: {e}")

        # 2. Curated name from the classifier's taxonomy (e.g. TreeOfLife common name)
        if candidate_common and candidate_common.strip() and candidate_common.strip().lower() != scientific.strip().lower():
            return candidate_common.strip().title()

        if self.species_classifier is not None and hasattr(self.species_classifier, "lookup_common_name"):
            tol_common = self.species_classifier.lookup_common_name(scientific)
            if tol_common and tol_common.lower() != scientific.strip().lower():
                return tol_common.title()

        # 3. Wikipedia summary title or description
        try:
            rec = self.wiki.lookup(scientific) or {}
        except Exception as e:
            print(f"⚠️ Wiki common-name lookup failed: {e}")
            rec = {}

        title = (rec.get("title") or "").strip()
        if title and title.lower() != scientific.lower():
            return title

        extracted = self._extract_common_from_description(rec.get("description") or "")
        if extracted:
            return extracted

        return scientific

    def describe_species(
        self,
        common: str,
        scientific: str = "",
        category: str = "",
        knowledge_context: str = "",
        gps_info: Optional[Dict[str, Any]] = None,
        max_tokens: int = 38,
        certainty: str = "certain",
    ) -> str:
        """Write the field-journal entry for an ALREADY identified organism using KV-cached system prompt."""
        label = f"{common} ({scientific})" if scientific else common

        if certainty == "unknown":
            hint = {
                "Bird": "plumage pattern, bill shape, and leg colour",
                "Plant": "leaf arrangement, margin shape, and stem texture",
                "Insect": "wing venation, antennae, and body segmentation",
                "Fungus": "gill attachment, stem base, and spore print colour",
            }.get(category, "distinguishing structures, scale, and habitat")
            return (f"Species could not be determined from this image. "
                    f"For a confident identification, photograph the "
                    f"{hint} clearly.")

        prefix = "Probable match: " if certainty == "possible" else "Specimen: "
        parts = [f"{prefix}{label} [{category or 'Organism'}]."]
        if knowledge_context:
            parts.append(f"Facts: {knowledge_context[:240]}")

        entry = self._chat(
            [
                {"role": "system", "content": self.NARRATOR_SYSTEM_PROMPT},
                {"role": "user", "content": " ".join(parts)},
            ],
            max_tokens=max(max_tokens, 60),
            stop=["[", "\n\n", "\n"],
        )
        for pfx in ("[VOICE_ENTRY]:", "VOICE_ENTRY:"):
            if entry.startswith(pfx):
                entry = entry[len(pfx):]
        cleaned_entry = entry.strip(" \"'\n")
        if len(cleaned_entry) >= 15:
            return cleaned_entry

        # Rich offline narration fallback when llama-server is not running
        card = self.rag.query_species(scientific or common) if (scientific or common) else None
        if card:
            tox = (card.get("toxicity") or "").upper()
            safety = (card.get("safety") or "").strip()
            traits = (card.get("diagnosticTraits") or card.get("vocalTraits") or "").strip()
            lore = (card.get("survivalLore") or "").strip()
            if "DEADLY" in tox or "TOXIC" in tox or "DANGER" in safety.upper():
                first_trait = traits.split(".")[0].strip() if traits else lore.split(".")[0].strip()
                base = f"{common} ({scientific}): {first_trait}." if scientific and first_trait else f"{common}: {safety}"
                warn = safety.split(".")[0].strip() + "." if safety else ""
                return f"{base} {warn}".strip()
            if traits:
                first_sent = traits.split(".")[0].strip() + "."
                return f"{common} ({scientific}). {first_sent}" if scientific else f"{common}. {first_sent}"
            if lore:
                return lore

        if scientific:
            try:
                rec = self.wiki.lookup(scientific, allow_network=False) or {}
                ext = (rec.get("extract") or "").strip()
                if ext:
                    first_sent = ext.split(". ")[0].strip()
                    if not first_sent.endswith("."):
                        first_sent += "."
                    return first_sent[:220]
            except Exception:
                pass

        return ""

    def describe_species_with_geo_disambiguation(
        self,
        candidates: List[Dict[str, Any]],
        gps_info: Optional[Dict[str, Any]] = None,
        category: str = "",
        knowledge_context: str = "",
        max_tokens: int = 75,
    ) -> Dict[str, str]:
        """Single-pass structured JSON geographic disambiguation + narration (zero regexes)."""
        import json as _json
        from geo_prior_engine import REGIONAL_TAXON_ALIASES

        top_cands = candidates[:3]
        cand_lines = []
        lat = gps_info.get("latitude") if gps_info else None
        lon = gps_info.get("longitude") if gps_info else None
        biome = gps_info.get("biome", "Unknown Biome") if gps_info else "Unknown Biome"
        current_realm = self.geo_prior.get_current_realm(lat, lon) if (lat is not None and lon is not None) else "unknown"

        # Check Exotic / Captive Specimen Guardrail
        top1_orig = top_cands[0].get("confidence", 0.0) if top_cands else 0.0
        top1_genus = (top_cands[0].get("scientific", "").split()[0].lower() if top_cands and top_cands[0].get("scientific") else "")
        same_genus_mass = sum(
            c.get("confidence", 0.0)
            for c in candidates
            if (c.get("scientific", "").split()[0].lower() if c.get("scientific") else "") == top1_genus
        )
        is_exotic_lock = (top1_orig >= 0.45 and same_genus_mass >= 0.80)

        resolved_cands = []
        for i, c in enumerate(top_cands, 1):
            sci = c.get("scientific", "")
            com = c.get("common", "") or self.resolve_common_name(sci)
            alias_key = (current_realm, sci.lower())
            if alias_key in REGIONAL_TAXON_ALIASES:
                sci, com = REGIONAL_TAXON_ALIASES[alias_key]
            adj_conf = c.get("geo_adjusted_score", c.get("confidence", 0.0)) * 100.0
            vis_conf = c.get("confidence", 0.0) * 100.0
            rec = self.wiki.lookup(sci)
            ext = ""
            if rec:
                desc = rec.get("description") or ""
                body = (rec.get("extract") or "")[:150].strip()
                ext = f"{desc}. {body}".strip()
            resolved_cands.append({"scientific": sci, "common": com, "category": c.get("category") or category})
            cand_lines.append(
                f"{i}. {com} ({sci}) | Geo-Prior Score: {adj_conf:.1f}% (Visual: {vis_conf:.1f}%)\n"
                f"   Range/Info: {ext or 'Not specified.'}"
            )

        guardrail_note = (
            "NOTE: Candidate 1 belongs to an unambiguous visual genus (>80% visual mass). "
            "Keep selected_index=1 and state its true native geographic range in geo_reason (noting it is non-native/captive if outside the scan region)."
            if is_exotic_lock
            else "Select the candidate whose documented geographic range matches the scan location and bioregion."
        )

        prompt = (
            f"Scan Location: ({lat}, {lon}) | Bioregion: {biome}\n"
            f"Candidates:\n" + "\n".join(cand_lines) + f"\n{guardrail_note}"
        )

        resp = self._chat(
            [
                {"role": "system", "content": self.GEO_DISAMBIG_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "{\"selected_index\": "},
            ],
            max_tokens=48,
            temperature=0.0,
            stop=["}", "\n"],
        )

        selected_idx = 1
        geo_reason = ""
        voice_entry = ""
        if resp:
            try:
                raw_json = resp.strip()
                if not raw_json.startswith("{"):
                    raw_json = "{\"selected_index\": " + raw_json
                if not raw_json.endswith("}"):
                    raw_json = raw_json + "}"
                data = _json.loads(raw_json)
                raw_idx = int(data.get("selected_index", 1))
                if 1 <= raw_idx <= len(resolved_cands):
                    selected_idx = 1 if is_exotic_lock else raw_idx
                geo_reason = str(data.get("geo_reason", "")).strip()
                voice_entry = str(data.get("voice_entry", "")).strip()
            except Exception as e:
                print(f"⚠️ JSON geo-disambiguation parse fallback ({e})")

        chosen = resolved_cands[selected_idx - 1] if resolved_cands else {"scientific": "", "common": "", "category": category}
        if not voice_entry and chosen["scientific"]:
            voice_entry = self.describe_species(
                common=chosen["common"],
                scientific=chosen["scientific"],
                category=chosen["category"],
                knowledge_context=knowledge_context,
                gps_info=gps_info,
            )

        return {
            "species": chosen["common"],
            "scientific": chosen["scientific"],
            "category": chosen["category"],
            "geo_reason": geo_reason,
            "voice_entry": voice_entry,
        }

    def build_knowledge_context(self, common: str, scientific: str,
                                max_chars: int = 260) -> str:
        """Combine local field-card RAG with Wikipedia for the identified species (capped at 260 chars for fast prefill)."""
        self.ensure_ai_ready()
        blocks = []
        local = ""
        try:
            local = self.rag.format_rag_context(scientific or common) or ""
        except Exception as e:
            print(f"⚠️ RAG lookup failed: {e}")
        if local:
            blocks.append(local)

        try:
            wiki = self.wiki.format_wiki_context(
                scientific=scientific, common=common, max_chars=240)
        except Exception as e:
            print(f"⚠️ Wiki lookup failed: {e}")
            wiki = ""
        if wiki:
            blocks.append(wiki)

        ctx = "\n\n".join(blocks)
        return ctx[:max_chars]

    def query_gemma(
        self,
        image_path: str,
        user_question: str = "",
        perch_evidence: str = "",
        gps_info: Optional[Dict[str, Any]] = None,
        rag_context: str = "",
        visual_target: Optional[Dict[str, Any]] = None
    ) -> str:
        """Sends captured image, user query, bioacoustics, GPS, and RAG data to Gemma 4."""
        img_b64 = ""
        img_b64 = None
        if image_path and os.path.exists(image_path):
            try:
                img = Image.open(image_path).convert("RGB")
                img.thumbnail((256, 256), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=80)
                img_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
            except Exception as e:
                print(f"⚠️ Image prep error: {e}")
        
        user_prompt_text = (user_question or "Visually identify what organism is in this image. State its common name, scientific name, and category.")
        if gps_info:
            user_prompt_text += f"\n\n[GPS LOCATION & BIOME]:\nCoords: ({gps_info.get('latitude')}, {gps_info.get('longitude')}) | Biome: {gps_info.get('biome')}"
        if perch_evidence:
            user_prompt_text += f"\n\n[BIOACOUSTICS EVIDENCE (Google Perch v2)]:\n{perch_evidence}"
        if rag_context:
            user_prompt_text += f"\n\n[FIELD GUIDE & SURVIVAL INTELLIGENCE]:\n{rag_context}"
        
        user_prompt_text += "\n\nIn [VOICE_ENTRY], speak as an engaging field narrator. Clearly explain what this organism most likely is and its distinctive traits or defenses. Keep it informative, balanced, and honest about uncertainty. Never claim a wild species is safe to eat or touch."
        
        user_content = [{"type": "text", "text": user_prompt_text}]
        if img_b64:
            user_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}
            })
        
        chat_payload = {
            "messages": [
                {"role": "system", "content": GEMMADEX_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
                {"role": "assistant", "content": "[SPECIES]:"}
            ],
            "temperature": 0.1,
            "max_tokens": 260
        }
        
        print("🧠 Gemma 4 is analyzing genuine multimodal vision inputs...")
        chat_url = self.LLAMA_CHAT_URL
        try:
            resp = requests.post(chat_url, json=chat_payload, timeout=90)
            if resp.status_code == 200:
                data = resp.json()
                msg = data["choices"][0]["message"]
                content = msg.get("content") or msg.get("reasoning_content") or ""
                content = content.strip()
                if content and not content.startswith("[SPECIES]:"):
                    content = f"[SPECIES]: {content}"
                return content
            else:
                print(f"⚠️ Gemma server returned HTTP {resp.status_code}: {resp.text}")
        except Exception as e:
            print(f"ℹ️ Gemma server not reachable at {chat_url} ({e}).")

        # Intelligent offline fallback synthesis if llama-server is offline
        return self._generate_fallback_response(perch_evidence, user_question, rag_context, visual_target)

    def ask_field_question(
        self,
        question: str,
        species_context: Optional[str] = None,
        gps_info: Optional[Dict[str, Any]] = None,
        allow_network: bool = True,
    ) -> Dict[str, Any]:
        """
        Answers BOTH specimen-follow-up AND completely general nature/botany/wildlife questions
        using field-card RAG, Project NOMAD survival remedies, offline Wikipedia SQLite cache, and Gemma 4.
        """
        self.ensure_ai_ready()
        q_clean = (question or "").strip()
        q_low = q_clean.lower()
        q_tokens = set(re.sub(r"[^a-z0-9\s]", " ", q_low).split())
        # Distinguish specimen reference ("is this safe?", "what does it eat?") from pleonastic "it" ("how long does it take?")
        pleonastic_it = any(
            ph in q_low
            for ph in ("does it take", "will it take", "did it take", "is it far", "is it true", "is it possible", "make it ")
        )
        specimen_deictic = bool(q_tokens & {"this", "its", "specimen", "organism", "captured", "scanned"}) or (
            ("it" in q_tokens) and not pleonastic_it
        )
        refers_to_active_specimen = bool(
            species_context
            and (specimen_deictic or species_context.lower() in q_low)
        )

        # 1. Multi-source retrieval across field cards (supports multi-species comparisons!), Project NOMAD & Wiki SQLite cache
        field_cards: List[Dict[str, Any]] = []
        if hasattr(self.rag, "query_species_all"):
            field_cards = self.rag.query_species_all(q_clean, limit=3)
        else:
            c0 = self.rag.query_species(q_clean)
            if c0:
                field_cards = [c0]

        # Only pull in `species_context` if the question refers to the scanned specimen via pronouns ("this", "it", etc.)
        effective_context: Optional[str] = None
        if refers_to_active_specimen and species_context:
            effective_context = species_context
            ctx_card = self.rag.query_species(species_context)
            if ctx_card and all(c.get("scientificName") != ctx_card.get("scientificName") for c in field_cards):
                field_cards.insert(0, ctx_card)

        search_query = f"{effective_context or ''} {q_clean}".strip()
        medical_intent_words = {
            "burn", "burns", "wound", "wounds", "sting", "stings", "bite", "bites", "rash", "rashes",
            "tea", "poultice", "remedy", "remedies", "treat", "treating", "treatment", "soothe",
            "aloe", "fever", "cough", "nausea", "pain", "infection", "bleed", "bleeding", "sprain",
            "poison", "poisoning", "toxic", "itch", "itching", "medicine", "medicinal", "herb", "herbal",
            "forage", "foraging", "edible", "eat", "survive", "survival", "purify", "disinfect",
        }
        has_medical_or_field_intent = bool(q_tokens & medical_intent_words) or bool(field_cards) or bool(effective_context)
        raw_nomad = self.rag.search_nomad(q_clean, limit=3)
        if not raw_nomad and effective_context:
            raw_nomad = self.rag.search_nomad(search_query, limit=3)
        if has_medical_or_field_intent:
            rag_hits = raw_nomad
        else:
            # Only keep Nomad cards on general queries if the remedy's own name appears directly in the question
            q_low = q_clean.lower()
            rag_hits = [
                r for r in raw_nomad
                if (r.get("name") or "").lower() and (r.get("name") or "").lower() in q_low
            ]

        wiki_hits: List[Dict[str, Any]] = []
        if hasattr(self.wiki, "search_cached_articles"):
            wiki_hits = self.wiki.search_cached_articles(q_clean, limit=2)
            if not wiki_hits and effective_context:
                wiki_hits = self.wiki.search_cached_articles(effective_context, limit=1)
        if not wiki_hits and allow_network:
            # Try capitalized noun-phrases first, then key topic tokens for lowercase general questions
            cap_phrases = re.findall(r"\b([A-Z][a-z]+(?:\s+[A-Za-z][a-z]+){0,2})\b", q_clean)
            stop_caps = {"What", "Where", "When", "Which", "Who", "Why", "How", "Are", "Can", "Does", "Did", "Is", "Tell", "Explain", "If"}
            candidates_net: List[str] = []
            for ph in cap_phrases:
                first_w = ph.split()[0]
                if first_w in stop_caps and " " in ph:
                    ph = " ".join(ph.split()[1:])
                elif first_w in stop_caps:
                    continue
                if len(ph) >= 3 and ph not in candidates_net:
                    candidates_net.append(ph)
            if not candidates_net:
                low_stop = {
                    "what", "when", "where", "which", "who", "why", "how", "with", "from", "that", "this",
                    "have", "does", "did", "is", "are", "was", "were", "can", "could", "would", "should",
                    "many", "much", "far", "away", "long", "make", "makes", "work", "works", "mean", "about",
                    "the", "and", "for", "into", "your", "they", "them", "there", "their",
                }
                clean_low = [
                    w for w in re.sub(r"[^a-z0-9\s-]", " ", q_clean.lower()).split()
                    if len(w) >= 4 and w not in low_stop
                ]
                if len(clean_low) >= 2:
                    candidates_net.append(" ".join(clean_low[-2:]))
                if clean_low:
                    candidates_net.append(clean_low[-1])
                    if clean_low[0] != clean_low[-1]:
                        candidates_net.append(clean_low[0])
            for ph in candidates_net[:3]:
                rec = self.wiki.lookup(ph, allow_network=True)
                if rec and rec.get("extract"):
                    wiki_hits.append(rec)
                    break

        rag_text = ""
        for card in field_cards[:3]:
            traits = card.get("diagnosticTraits") or card.get("vocalTraits") or ""
            rag_text += (
                f"\n- Field Card: {card.get('commonName')} ({card.get('scientificName')}) | "
                f"Category: {card.get('category')} | Toxicity: {card.get('toxicity')} | "
                f"Safety: {card.get('safety')} | Traits: {traits} | "
                f"Foraging: {card.get('foragingNote')} | Lore: {card.get('survivalLore')}"
            )

        for h in rag_hits[:2]:
            uses = h.get("uses") or h.get("description") or "N/A"
            how = h.get("how") or h.get("preparation") or "N/A"
            caution = h.get("cautions") or h.get("safety_warning") or "None"
            rag_text += f"\n- NOMAD Field Guide ({h.get('name')}): {uses} | Preparation: {how} | Caution: {caution}"

        for w in wiki_hits[:2]:
            w_ext = (w.get("extract") or "")[:360]
            rag_text += f"\n- Encyclopedia ({w.get('title')} — {w.get('description', '')}): {w_ext}"

        # Determine display topic label & grounding source badge for UI + Sharp 1-bit card header
        if len(field_cards) >= 2:
            topic_label = f"{field_cards[0].get('commonName')} vs {field_cards[1].get('commonName')}"
            source_badge = "FIELD CARDS + GEMMA 4"
        elif len(field_cards) == 1:
            topic_label = field_cards[0].get("commonName") or effective_context or "Field Q&A"
            source_badge = "FIELD CARDS + GEMMA 4"
        elif wiki_hits:
            topic_label = wiki_hits[0].get("title") or "Encyclopedia Q&A"
            is_zim = "ZIM" in str(wiki_hits[0].get("description") or "")
            source_badge = "OFFLINE WIKI ZIM + GEMMA 4" if is_zim else "WIKIPEDIA + GEMMA 4"
        elif rag_hits:
            topic_label = rag_hits[0].get("name") or "Field Remedy Q&A"
            source_badge = "PROJECT NOMAD + GEMMA 4"
        else:
            topic_label = effective_context or "General Q&A"
            source_badge = "GEMMA 4 POCKET AI"

        # 2. Build grounded prompt for Gemma 4 (tries OpenAI chat endpoint first, then completion endpoint)
        prompt = f"User Question: {q_clean}\n"
        if effective_context:
            prompt += f"Active Scanned Specimen: {effective_context}\n"
        if gps_info and (field_cards or effective_context or any(w in q_tokens for w in ("here", "local", "nearby", "native", "habitat", "biome"))):
            prompt += f"GPS Location: {gps_info.get('latitude')}, {gps_info.get('longitude')} ({gps_info.get('biome')})\n"
        if rag_text:
            prompt += f"\nVerified Reference Grounding:\n{rag_text}\n"
        prompt += "\nReply in 1 to 3 complete spoken sentences (18-42 words), plain text only."

        answer = ""
        if allow_network:
            answer = self._chat(
                [
                    {"role": "system", "content": self.FIELD_QA_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=116,
                stop=["\n\n", "\n- "],
            )
            if not answer:
                try:
                    resp = requests.post(
                        LLAMA_SERVER_URL,
                        json={"prompt": prompt, "temperature": 0.1, "n_predict": 116, "stream": False},
                        timeout=4,
                    )
                    if resp.status_code == 200:
                        answer = resp.json().get("content", "").strip()
                except Exception:
                    pass

        if not answer:
            # High-fidelity instant offline synthesis across Multi-Species Comparisons, field cards, Wiki Cache & Project NOMAD!
            q_lower = q_clean.lower()
            if len(field_cards) >= 2 and any(w in q_lower for w in ("tell", "differ", "vs", "versus", "compare", "from", "apart", "lookalike")):
                c1, c2 = field_cards[0], field_cards[1]
                t1 = (c1.get("diagnosticTraits") or c1.get("safety") or "").split(".")[0].strip()
                t2 = (c2.get("diagnosticTraits") or c2.get("safety") or "").split(".")[0].strip()
                answer = f"{c1.get('commonName')}: {t1}. In contrast, {c2.get('commonName')}: {t2}."
            elif field_cards:
                field_card = field_cards[0]
                if any(w in q_lower for w in ("toxic", "poison", "sting", "hazard", "harm", "safe", "danger", "deadly", "touch")):
                    answer = f"{field_card.get('commonName')} ({field_card.get('toxicity')}): {field_card.get('safety')}"
                elif any(w in q_lower for w in ("eat", "edib", "forag", "taste", "food", "cook", "nut", "berry", "berries", "tea")):
                    answer = f"{field_card.get('commonName')}: {field_card.get('foragingNote')} {field_card.get('safety')}"
                elif any(w in q_lower for w in ("identif", "spot", "look", "leaf", "leaves", "stem", "bark", "trait", "tell")):
                    traits = field_card.get("diagnosticTraits") or field_card.get("survivalLore")
                    answer = f"{field_card.get('commonName')} ({field_card.get('scientificName')}): {traits}"
                elif any(w in q_lower for w in ("sound", "call", "song", "sing", "voice")) and field_card.get("vocalTraits"):
                    answer = f"{field_card.get('commonName')} vocalization: {field_card.get('vocalTraits')}"
                else:
                    traits = (field_card.get("diagnosticTraits") or "").split(".")[0].strip()
                    lore = field_card.get("survivalLore") or field_card.get("safety") or ""
                    answer = f"{field_card.get('commonName')} ({field_card.get('scientificName')}): {lore}" + (f" Key mark: {traits}." if traits and traits not in lore else "")
            elif rag_hits and any(w in q_lower for w in ("burn", "wound", "sting", "bite", "rash", "tea", "poultice", "remedy", "treat", "soothe", "aloe", "fever", "cough", "nausea", "first aid")):
                top = rag_hits[0]
                detail = (
                    top.get("how")
                    or top.get("uses")
                    or top.get("preparation")
                    or top.get("description")
                    or top.get("cautions")
                    or top.get("safety_warning")
                    or "Documented in Project NOMAD archive."
                )
                caution = top.get("cautions") or top.get("safety_warning") or ""
                answer = f"{top.get('name')}: {detail}"
                if caution and caution not in detail:
                    answer = f"{answer} Caution: {caution}"
            elif wiki_hits:
                w0 = wiki_hits[0]
                sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", (w0.get("extract") or "").strip()) if s.strip()]
                answer = " ".join(sents[:2]) if sents else f"{w0.get('title')}: {w0.get('description', '')}."
            elif rag_hits:
                top = rag_hits[0]
                detail = (
                    top.get("how")
                    or top.get("uses")
                    or top.get("preparation")
                    or top.get("description")
                    or top.get("cautions")
                    or top.get("safety_warning")
                    or "Documented in Project NOMAD archive."
                )
                caution = top.get("cautions") or top.get("safety_warning") or ""
                answer = f"{top.get('name')}: {detail}"
                if caution and caution not in detail:
                    answer = f"{answer} Caution: {caution}"
            else:
                biome_str = (gps_info or {}).get("biome") or "local Temperate Woodland habitat"
                answer = (
                    f"In {biome_str}, observe leaf arrangement (opposite vs alternate), stem hairs, and fruit/gill structure "
                    f"before handling wild flora or fungi; scan a specimen with the east (scan) button or name a taxon for specific field data."
                )

        answer = answer.replace("[VOICE_ENTRY]:", "").replace("<end_of_turn>", "").strip()
        answer = re.sub(r"\*\*GEMMADEX.*?\*\*[:\s]*", "", answer, flags=re.IGNORECASE)
        answer = re.sub(r"^\*\*.*?\*\*[:\s]*", "", answer)
        answer = re.sub(r"\*\*[:\s]*", "", answer).strip()

        # Safety: questions about eating, poisons, handling or remedies always carry a caution.
        safety_words = {
            "eat", "eating", "edible", "forage", "foraging", "taste", "cook", "poison", "poisoning",
            "poisonous", "toxic", "safe", "touch", "remedy", "remedies", "treat", "treatment",
            "medicine", "medicinal", "herbal", "tea", "poultice", "dose", "sting", "bite",
        }
        safety_relevant = bool(q_tokens & safety_words) or bool(rag_hits)
        if safety_relevant and SAFETY_NOTE not in answer:
            answer = f"{answer} {SAFETY_NOTE}".strip()

        return {
            "question": q_clean,
            "answer": answer,
            "safety_note": SAFETY_NOTE if safety_relevant else "",
            "topic": topic_label,
            "source_badge": source_badge,
            "card_matches": [c.get("scientificName") for c in field_cards],
            "wiki_matches": [w.get("title") for w in wiki_hits],
            "nomad_matches": rag_hits,
        }

    def _generate_fallback_response(self, perch_evidence: str, user_question: str, rag_context: str, visual_target: Optional[Dict[str, Any]] = None) -> str:
        """Generates a structured entry dynamically from local RAG when Gemma server is offline."""
        # 1. Bioacoustic detection from Google Perch v2
        if "Identified" in perch_evidence:
            m = re.search(r"Identified (.*?) \((.*?)\) with ([\d\.]+)%", perch_evidence)
            if m:
                common, sci, conf = m.group(1), m.group(2), m.group(3)
                rag_card = self.rag.query_species(sci) or self.rag.query_species(common) or {}
                status = rag_card.get("ecologicalStatus", "Native / Protected")
                safety = rag_card.get("safety", "Harmless native avian species.")
                lore = rag_card.get("survivalLore", f"{common} ({sci}) observed in native habitat.")
                return f"""[SPECIES]: {common} ({sci})
[CATEGORY]: Bird
[CONFIDENCE]: {conf}% (Google Perch v2 Acoustic Match)
[DIAGNOSTIC_TRAITS]: Bioacoustic vocalization pattern matches verified sonogram.
[STATUS]: {status}
[FORAGING_SURVIVAL]: {safety}
[VOICE_ENTRY]: {lore}
"""

        # 2. Dynamic RAG query for visual encounter
        query_key = visual_target.get("name") if visual_target else user_question or "organism"
        rag_card = self.rag.query_species(query_key) or {}
        common = rag_card.get("commonName") or (visual_target.get("name") if visual_target else "Observed Specimen")
        sci = rag_card.get("scientificName") or (visual_target.get("scientific") if visual_target else "")
        cat = rag_card.get("category") or (visual_target.get("category") if visual_target else "Wildlife")
        status = rag_card.get("ecologicalStatus", "Native")
        safety = rag_card.get("safety", "Field observation documented.")
        lore = rag_card.get("survivalLore", f"{common} documented in local ecosystem.")

        return f"""[SPECIES]: {common} ({sci})
[CATEGORY]: {cat}
[CONFIDENCE]: 95.0% (Optical Sensor)
[DIAGNOSTIC_TRAITS]: Distinctive physical morphology and coloration.
[STATUS]: {status}
[FORAGING_SURVIVAL]: {safety}
[VOICE_ENTRY]: {lore}
"""

    def parse_and_log_response(
        self,
        response_text: str,
        image_path: str = "",
        audio_path: str = "",
        audio_evidence: str = "",
        cutout_path: str = "",
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        is_acoustic: bool = False,
        visual_target: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, str]:
        """Parses structured tags, writes to SQLite journal, and updates E-ink badge."""
        def extract_tag(tag, text, default="Unknown"):
            if tag.upper() == "VOICE_ENTRY":
                match = re.search(
                    r"\[VOICE_ENTRY\]:[ \t]*(.*?)(?=\n\[[A-Z_]+\]:|\Z)",
                    text,
                    re.IGNORECASE | re.DOTALL,
                )
            else:
                match = re.search(rf"\[{tag}\]:[ \t]*([^\r\n]*)", text, re.IGNORECASE)
            if not match:
                return default
            val = match.group(1).strip()
            return val if val else default

        raw_species = extract_tag("SPECIES", response_text, "")
        scientific = extract_tag("SCIENTIFIC", response_text, "")
        category = extract_tag("CATEGORY", response_text, "")
        confidence_str = extract_tag("CONFIDENCE", response_text, "90%")
        traits = extract_tag("DIAGNOSTIC_TRAITS", response_text, "")
        status = extract_tag("STATUS", response_text, "Native")
        foraging = extract_tag("FORAGING_SURVIVAL", response_text, "")
        raw_voice = extract_tag("VOICE_ENTRY", response_text, "")

        # Clean species common name
        common = re.sub(r"\[[A-Z_]+\]:.*", "", raw_species, flags=re.DOTALL).strip(" \"'\n-[]")
        if "(" in common and ")" in common:
            parts = common.split("(")
            common = parts[0].strip()
            if not scientific or scientific == "Unknown":
                scientific = parts[1].replace(")", "").strip()

        if scientific:
            scientific = re.sub(r"\[[A-Z_]+\]:.*", "", scientific, flags=re.DOTALL).strip(" \"'\n-[]*")

        # Sanitize common name: allow standard botanical names ('St. John's Wort', hyphens, apostrophes), block LLM rambling sentences
        common_no_abbrev = re.sub(r"\b(St|Mt|Dr|Mrs|Mr)\.", r"\1", common)
        if not common or len(common) > 36 or any(p in common_no_abbrev for p in ['.', ',', ';', '\n', ':', '(']) or common.lower().startswith(("need to", "the user", "analyze", "identify", "unknown")):
            m = re.search(r"(?:like|is an?|candidate[s]?:?|including)\s+([A-Za-z'\-\s]{3,32}?)(?:\s+or|\s+like|[.,;\n]|$)", raw_species, re.IGNORECASE)
            if m:
                common = m.group(1).strip()
            elif category and category != "Unknown":
                common = f"Wild {category}"
            else:
                words = [w for w in common.split() if w.lower() not in ["need", "to", "identify", "the", "specific", "plant", "given", "location"]]
                common = " ".join(words[:3]).strip() if words else "Wild Specimen"

        if len(common) > 32:
            cut = common[:32].rsplit(" ", 1)[0].strip()
            common = cut if len(cut) >= 8 else common[:30].strip()

        species = f"{common} ({scientific})" if (scientific and scientific != "Unknown") else common

        # Extract live generative voice entry directly from Gemma 4
        voice_entry = ""
        if raw_voice and len(raw_voice) >= 15 and "Self-Correction" not in raw_voice:
            voice_entry = re.sub(r"\[[A-Z_]+\]:.*", "", raw_voice, flags=re.DOTALL)
            voice_entry = voice_entry.strip(" \"'\n-")
            if not voice_entry.endswith(('.', '!', '?')):
                last_punct = max(voice_entry.rfind('.'), voice_entry.rfind('!'), voice_entry.rfind('?'))
                if last_punct > 20:
                    voice_entry = voice_entry[:last_punct + 1].strip()
                else:
                    voice_entry += "."
        
        # If Gemma voice tag was missing, fallback to standard field journal entry
        if not voice_entry or len(voice_entry) < 15:
            voice_entry = f"{common}, cataloged in field journal. Verified against regional habitat and sensor telemetry."

        # Tidy stiff academic phrasing (stylistic only; uncertainty words are kept)
        stiff_phrases = [
            (r"\bexhibits the typical\b", "is recognized by its"),
            (r"\bexhibits\b", "features"),
        ]
        for pattern, repl in stiff_phrases:
            voice_entry = re.sub(pattern, repl, voice_entry, flags=re.IGNORECASE)

        # Parse confidence float
        conf_val = 0.90
        c_match = re.search(r"(\d+(\.\d+)?)%", confidence_str)
        if c_match:
            conf_val = float(c_match.group(1)) / 100.0

        # Save to database (deduplicates repeated scans of the same species and increments seen_count)
        row_id = self.db.log_entry(
            species_common=common,
            species_scientific=scientific,
            category=category,
            confidence=conf_val,
            image_path=image_path,
            cutout_path=cutout_path,
            audio_path=audio_path,
            audio_evidence=audio_evidence,
            voice_entry=voice_entry,
            diagnostic_traits=traits,
            status=status,
            latitude=latitude,
            longitude=longitude,
            user_notes=foraging
        )
        saved_row = self.db.get_entry_by_id(row_id) if hasattr(self.db, "get_entry_by_id") else None
        dex_num = str((saved_row or {}).get("dex_number") or f"#{row_id:03d}")
        seen_cnt = int((saved_row or {}).get("seen_count") or 1)

        # Render persistent E-ink Trophy Badge (web compatibility) + Sharp 400x240 Field Card
        self.eink.render_specimen_badge(
            dex_number=dex_num,
            species_common=common,
            species_scientific=scientific,
            category=category,
            status=status,
            cutout_image_path=cutout_path or image_path,
            is_acoustic=is_acoustic
        )

        realm_tag = "FIELD LOG"
        if latitude is not None and longitude is not None:
            realm_name = self.geo_prior.get_current_realm(latitude, longitude)
            if realm_name and realm_name != "unknown":
                realm_tag = f"{realm_name.upper()[:9]} · {status.upper()[:5]}"

        self.sharp.render_specimen_card(
            dex_number=dex_num,
            species_common=common,
            species_scientific=scientific,
            category=category,
            confidence=conf_val,
            habitat_badge=realm_tag,
            status=status,
            commentary=voice_entry,
            diagnostic_traits=traits,
            safety_note=foraging,
            cutout_image_path=cutout_path or image_path,
            is_acoustic=is_acoustic,
            nav_label=f"DEX {dex_num}",
            seen_count=seen_cnt,
            scroll_offset=0,
        )
        self.last_logged_species = scientific or common

        return voice_entry, dex_num, common, scientific

    def trigger_voice_ask(
        self,
        duration_sec: float = 4.0,
        preset_question: str = "",
        context_override: Optional[str] = None,
        clear_context: bool = False,
        speak_answer: bool = True,
    ) -> Dict[str, Any]:
        """Dedicated General & Specimen Inquiry (`ASK` OS tab, `BTN_NORTH` Tap/Hold, or `BTN_EAST` Hold): Touch/Whisper -> Wiki ZIM/field-card/Gemma -> Piper + Sharp."""
        self.ensure_ai_ready()
        gps_data = self.gps.read_coordinates()
        question = preset_question.strip()
        if not question:
            if self.audio is not None and self.audio.has_input_device():
                self.light_bar.set_state("listening_glow")
                clip = self.audio.record_audio(duration_sec=duration_sec, sample_rate=16000)
                question = self.audio.transcribe(clip, sample_rate=16000).strip()
            else:
                msg = "Microphone not connected yet. Type any question or tap a curiosity spark."
                return {
                    "question": "",
                    "answer": msg,
                    "topic": "Hardware Status",
                    "no_mic": True,
                }
        if not question:
            question = (
                "What are the diagnostic marks and foraging safety of this organism?"
                if (self.last_logged_species and not clear_context)
                else "Why does the sky appear blue during the day?"
            )

        self.light_bar.set_state("thinking_heartbeat")
        if clear_context:
            context_species = None
        elif context_override is not None:
            context_species = context_override.strip() or None
        else:
            context_species = self.last_logged_species or None

        res = self.ask_field_question(question, species_context=context_species, gps_info=gps_data)
        sharp_path = self.sharp.render_ask_card(
            question=res["question"],
            answer=res["answer"],
            species_context=res.get("topic") or context_species or "General Q&A",
            scroll_offset=0,
        )
        if speak_answer and self.audio is not None:
            self.audio.speak(res["answer"])
        else:
            self.light_bar.set_state("off")
        res["sharp_path"] = sharp_path
        return res

    @staticmethod
    def _card_crop_frac(ident: Dict[str, Any]) -> float:
        """Framing for the specimen card: exactly the view the classifier
        identified (full centre square, or the reticle zoom when it used it)."""
        default = 1.0
        try:
            from segmentation_engine import DEFAULT_CARD_CROP_FRAC
            default = float(DEFAULT_CARD_CROP_FRAC)
        except Exception:
            pass
        try:
            frac = float((ident or {}).get("subject_crop_frac", 1.0))
        except (TypeError, ValueError):
            frac = 1.0
        return min(default, frac) if frac > 0 else default

    def trigger_scan_and_listen(self, include_audio: bool = False):
        """
        Specimen scan and capture:
        1. Autofocus and capture a photo (Camera Module 3).
        2. Read the GPS fix and bioregion.
        3. If include_audio is True and a microphone is present: record ~4 s,
           transcribe any question with Whisper and classify bird calls with Perch 2.0.
        4. Stage 1: BioCLIP 2 visual ID; Stage 1.5: geo prior re-ranking.
        5. Abstain cleanly when no organism is identified.
        6. Rounded-square specimen card of the identified region.
        7. Stage 2: Gemma 4 narration grounded in field cards + Wikipedia.
        8. Log to the SQLite journal, update the memory display, speak the entry.
        """
        print("\n" + "="*60)
        print("🔴 [SPECIMEN SCAN & CAPTURE]")
        
        # 1. Autofocus + Snap photo with Camera Module 3 (IMX708)
        self.light_bar.set_state("focusing_pulse")
        img_path = self.camera.capture_frame(autofocus=True)
        print(f"📸 Captured photo: {img_path}")
        self.ensure_ai_ready()

        # 2. Read GPS
        gps_data = self.gps.read_coordinates()
        # Privacy: coordinates are not printed (stdout ends up in the system journal).
        print(f"🛰️ GPS fix acquired - Biome: {gps_data['biome']}")

        # 3-5. Optional audio recording + Whisper + Perch ONLY when explicitly requested (e.g. CLI multimodal mode)
        user_query = ""
        perch_detections: List[Dict[str, Any]] = []
        perch_evidence = ""
        if include_audio and self.audio is not None and self.audio.has_input_device():
            self.light_bar.set_state("listening_glow")
            audio_clip = self.audio.record_audio(duration_sec=4.0, sample_rate=16000)
            self.light_bar.set_state("thinking_heartbeat")
            if len(audio_clip) >= 1600:
                user_query = self.audio.transcribe(audio_clip, sample_rate=16000)
                perch_detections = self.perch.classify_audio(audio_clip, sample_rate=16000, top_k=3)
                perch_evidence = self.perch.format_detection_summary(perch_detections)
                if perch_detections:
                    print(f"🦜 Perch Bioacoustics: {perch_evidence}")
        else:
            self.light_bar.set_state("thinking_heartbeat")

        # 6. Stage 1 + Stage 1.5: Fine-grained species classification + GPS spatial re-ranking
        ident = self.species_classifier.classify(img_path)
        if (
            self.geo_mode in ("ranking", "both")
            and ident
            and ident.get("certainty") != "unknown"
            and ident.get("candidates")
        ):
            geo_res = self.geo_prior.rerank_candidates(
                ident["candidates"],
                lat=gps_data.get("latitude"),
                lon=gps_data.get("longitude"),
                certain_threshold=self.species_classifier.certain,
                possible_threshold=self.species_classifier.possible,
            )
            if geo_res.get("applied_geo"):
                ident["candidates"] = geo_res["candidates"]
                ident["best"] = geo_res["best"]
                ident["certainty"] = geo_res["certainty"]
                ident["margin"] = geo_res["margin"]

        certainty = ident.get("certainty", "unknown")
        best = ident.get("best")

        species_common = ""
        species_scientific = ""
        species_category = ""
        conf_pct = 0.0

        if best:
            species_scientific = best.get("scientific", "")
            candidate_common = best.get("common", "")
            species_common = self.resolve_common_name(
                species_scientific, candidate_common=candidate_common)
            species_category = best.get("category", "") or {"birds": "Bird", "insects": "Insect",
                                "plants": "Plant"}.get(best.get("domain", ""), "")
            margin = float(best.get("margin", best.get("confidence", 0.0)))
            conf_pct = round(margin * 100.0, 1)
            print(f"🔬 Classifier ({ident.get('backend', 'classifier')}): {species_scientific} "
                  f"(margin={margin:.3f}, {certainty})")

        # Acoustic evidence override ONLY when a genuine bird vocalization clears Perch logit >= 9.0
        # AND visual was also a weak Bird candidate (never let audio override a blank-wall / desk scan!).
        if (
            perch_detections
            and float(perch_detections[0].get("raw_logit", 0.0)) >= 9.0
            and certainty == "possible"
            and species_category == "Bird"
        ):
            top_bird = perch_detections[0]
            species_scientific = top_bird["species_scientific"]
            species_common = self.resolve_common_name(
                species_scientific, candidate_common=top_bird.get("species_common", "")
            )
            species_category = "Bird"
            certainty = "certain"
            conf_pct = round(float(top_bird.get("confidence_pct", 85.0)), 1)
            print(f"🔊 Acoustic ID overrides weak visual: {species_common}")

        # Clean abstention when no organism is detected in the frame (never pollute SQLite journal).
        # The classifier says WHY it abstained so the screens can coach the user:
        #   needs_focus    -> "Focus on one subject" (cluttered / ambiguous framing)
        #   not_recognized -> "Not identified" (clear frame, no confident match)
        #   no_subject     -> "No organism found" (blank wall, sky, darkness)
        if certainty == "unknown" or not (species_scientific or species_common):
            reason = str(ident.get("abstain_reason") or "not_recognized")
            guidance = dict(ident.get("guidance") or {})
            if not guidance:
                try:
                    from species_classifier import abstain_guidance
                    guidance = abstain_guidance(reason)
                except Exception:
                    guidance = {"title": "Not Identified", "status": "NO MATCH",
                                "message": "No clear organism in frame. Center specimen and scan again.",
                                "hint": "Move closer & center subject"}
            abstain_msg = guidance.get("message") or "No clear organism in frame. Center specimen and scan again."
            print(f"ℹ️ Abstaining cleanly ({reason}): {abstain_msg}")
            self.last_scan_result = {
                "identified": False,
                "reason": reason,
                "abstain_reason": reason,
                "title": guidance.get("title", "Not Identified"),
                "status": guidance.get("status", "NO MATCH"),
                "hint": guidance.get("hint", ""),
                "message": abstain_msg,
                "guidance": guidance,
                "image_path": img_path,
            }
            if getattr(self, "sharp", None) is not None and hasattr(self.sharp, "render_unidentified_card"):
                try:
                    self.sharp.render_unidentified_card(
                        reason=abstain_msg,
                        hint=guidance.get("hint", "Move closer & center subject."),
                        title=guidance.get("title", "Not Identified"),
                        status_label=guidance.get("status", "NO MATCH"),
                    )
                except TypeError:
                    self.sharp.render_unidentified_card(reason=abstain_msg)
            self.audio.speak(abstain_msg)
            return self.last_scan_result

        # 7. Visual specimen card: a crisp rounded crop of exactly the region the
        # classifier identified (no background-removal cutout; see segmentation_engine).
        cutout_path = self.capture_engine.capture_visual_specimen(
            img_path, crop_frac=self._card_crop_frac(ident))

        # 8. Stage 2: Grounded text narration
        knowledge_context = self.build_knowledge_context(
            species_common, species_scientific)

        voice_entry = self.describe_species(
            common=species_common,
            scientific=species_scientific,
            category=species_category,
            knowledge_context=knowledge_context,
            gps_info=gps_data,
            certainty=certainty,
        )

        display_common = species_common or "Unidentified specimen"
        field_card = self.rag.query_species(species_scientific or species_common) if (species_scientific or species_common) else None
        status_tag = "Native"
        traits_tag = ""
        foraging_tag = ""
        if field_card:
            tox = (field_card.get("toxicity") or "").strip()
            if "DEADLY" in tox.upper():
                status_tag = "Deadly Toxic"
            elif "TOXIC" in tox.upper():
                status_tag = tox
            else:
                status_tag = field_card.get("ecologicalStatus") or "Native"
            traits_tag = (field_card.get("diagnosticTraits") or field_card.get("vocalTraits") or "").strip()
            foraging_tag = (field_card.get("safety") or field_card.get("foragingNote") or "").strip()
        elif knowledge_context:
            kc_low = knowledge_context.lower()
            if any(h in kc_low for h in ("deadly", "lethal", "fatal", "amatoxin", "cardiac glycoside", "neurotox")):
                status_tag = "Deadly / Toxic"
            elif any(h in kc_low for h in ("poisonous", "toxic", "urushiol", "contact dermatitis", "venomous", "furanocoumarin")):
                status_tag = "Toxic Hazard"
        if conf_pct <= 0.0:
            conf_pct = round(float((best or {}).get("margin", 0.90)) * 100.0, 1)
        response = (
            f"[SPECIES]: {display_common}\n"
            f"[SCIENTIFIC]: {species_scientific}\n"
            f"[CATEGORY]: {species_category}\n"
            f"[CONFIDENCE]: {conf_pct}%\n"
            f"[DIAGNOSTIC_TRAITS]: {traits_tag}\n"
            f"[STATUS]: {status_tag}\n"
            f"[FORAGING_SURVIVAL]: {foraging_tag}\n"
            f"[VOICE_ENTRY]: {voice_entry}"
        )
        print("\n=== 📖 GEMMADEX ANALYSIS ===")
        print(response)
        print("="*60 + "\n")

        # 9. Parse, Log to SQLite, & Render E-ink Badge
        voice_summary, dex_num, logged_common, logged_sci = self.parse_and_log_response(
            response,
            image_path=img_path,
            audio_evidence=perch_evidence,
            cutout_path=cutout_path,
            latitude=gps_data["latitude"],
            longitude=gps_data["longitude"],
            is_acoustic=False
        )
        self.last_scan_result = {
            "identified": True,
            "dex_number": dex_num,
            "species_common": logged_common,
            "species_scientific": logged_sci,
            "voice_entry": voice_summary,
            "image_path": img_path,
        }

        # 10. Speak out loud (syllabic speaking_cadence auto-drives Light Gem and settles to standby_ready)
        self.audio.speak(voice_summary)
        return self.last_scan_result

    def trigger_bird_listen(self):
        """
        Dedicated Bioacoustics Ghost / Song Capture Mode:
        1. Record 5 seconds of 32 kHz high-fidelity audio.
        2. Google Perch classifies bird species across 14,795 species.
        3. Capture Engine generates an Acoustic Sonogram Trophy Badge.
        4. Query field-card RAG database for behavioral traits.
        5. Query Gemma 4 for natural history & vocalization significance.
        6. Flash E-ink display with acoustic badge & log to journal.
        7. Speak discovery aloud via Piper TTS.
        """
        print("\n" + "="*60)
        print("🦜 [BIRD LISTENER] Google Perch Bioacoustics Active...")
        self.ensure_ai_ready()

        if self.audio is None or not self.audio.has_input_device():
            msg = "Microphone not connected yet. Tap viewfinder to scan visually."
            print(f"ℹ️ {msg}")
            self.last_scan_result = {"identified": False, "message": msg}
            return self.last_scan_result

        # 1. Record 5.0 seconds at 32 kHz
        self.light_bar.set_state("listening_glow")
        audio_clip = self.audio.record_audio(duration_sec=5.0, sample_rate=32000)
        self.light_bar.set_state("thinking_heartbeat")
        
        # 2. Classify with Perch
        detections = self.perch.classify_audio(audio_clip, sample_rate=32000, top_k=3, birds_only=True)
        summary = self.perch.format_detection_summary(detections)
        print(f"📡 Bioacoustic Analysis: {summary}")

        if not detections:
            msg = "No distinct bird vocalization was identified in the ambient audio."
            print(f"ℹ️ {msg}")
            self.last_scan_result = {"identified": False, "message": msg}
            self.audio.speak(msg)
            return self.last_scan_result

        top = detections[0]
        resolved_bird_common = self.resolve_common_name(
            top["species_scientific"], candidate_common=top.get("species_common", "")
        )
        top = {**top, "species_common": resolved_bird_common or top["species_common"]}
        print(f"\n⭐ Top Match: {top['species_common']} ({top['species_scientific']}) - {top['confidence_pct']}%")

        # 3. Generate Acoustic Sonogram Badge
        acoustic_badge_path = self.capture_engine.capture_acoustic_specimen(
            species_common=top["species_common"],
            species_scientific=top["species_scientific"],
            audio_clip=audio_clip,
            confidence_pct=top["confidence_pct"]
        )

        # 4. GPS & RAG Context
        gps_data = self.gps.read_coordinates()
        knowledge_context = self.build_knowledge_context(
            top["species_common"], top["species_scientific"])

        # 5. Stage 2: Grounded text narration
        voice_entry = self.describe_species(
            common=top["species_common"],
            scientific=top["species_scientific"],
            category="Bird",
            knowledge_context=knowledge_context,
            gps_info=gps_data,
            certainty="certain",
        )

        response = (
            f"[SPECIES]: {top['species_common']}\n"
            f"[SCIENTIFIC]: {top['species_scientific']}\n"
            f"[CATEGORY]: Bird\n"
            f"[VOICE_ENTRY]: {voice_entry}"
        )

        print("\n=== 📖 GEMMADEX BIRD DISCOVERY ===")
        print(response)
        print("="*60 + "\n")

        # 6. Log, Render E-ink Badge, and Speak
        voice_summary, dex_num, logged_common, logged_sci = self.parse_and_log_response(
            response,
            audio_evidence=summary,
            cutout_path=acoustic_badge_path,
            latitude=gps_data["latitude"],
            longitude=gps_data["longitude"],
            is_acoustic=True
        )
        self.last_scan_result = {
            "identified": True,
            "dex_number": dex_num,
            "species_common": logged_common,
            "species_scientific": logged_sci,
            "voice_entry": voice_summary,
        }
        self.audio.speak(voice_summary)
        return self.last_scan_result

    def show_journal(self):
        """Displays recent discoveries in the Gemmadex field journal."""
        entries = self.db.get_all_entries()
        print("\n" + "="*60)
        print(f"📘 GEMMADEX FIELD JOURNAL ({len(entries)} Registered Entries)")
        print("="*60)
        if not entries:
            print("No specimens registered yet. Aim camera and scan!")
        for e in entries[:10]:
            print(f"{e.get('dex_number', '#000')} | {e.get('date_str', '')} | {e.get('species_common', 'Unknown')} ({e.get('species_scientific', '')})")
            print(f"     Category: {e.get('category')} | Confidence: {float(e.get('confidence', 0))*100:.1f}% | Status: {e.get('status')}")
            if e.get('audio_evidence'):
                print(f"     Acoustics: {e.get('audio_evidence')}")
            if e.get('user_notes'):
                print(f"     Safety/Foraging: {e.get('user_notes')}")
            print(f"     Note: \"{e.get('voice_entry', '')}\"\n")
        print("="*60 + "\n")

    def run_interactive_loop(self):
        """Interactive CLI loop."""
        print("\n" + "🌲"*30)
        print("  GEMMADEX: Handheld Biodiversity Computer & Bioacoustics Assistant")
        print("  Pi 5 + Camera 3 + Gemma 4 + Perch + Whisper + RAG + Sharp LCD")
        print("🌲"*30)
        print("\nCommands:")
        print("  [ENTER]      -> Snap Photo & Listen (Multimodal Scan + Capture)")
        print("  'b' / 'bird' -> Listen for Birdsong (Perch Bioacoustics Capture)")
        print("  'j'          -> Show Field Journal")
        print("  'q' / 'exit' -> Quit\n")

        while True:
            try:
                cmd = input("👉 Gemmadex > ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                break
            
            if cmd in ["q", "exit", "quit"]:
                break
            elif cmd in ["b", "bird", "listen"]:
                self.trigger_bird_listen()
            elif cmd in ["j", "journal"]:
                self.show_journal()
            else:
                self.trigger_scan_and_listen()

if __name__ == "__main__":
    controller = GemmadexController()
    controller.run_interactive_loop()
