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
Wikipedia knowledge engine for GemmaDex.

Offline-first lookup order:
  1. SQLite summary cache (`wiki_cache.sqlite3` in GEMMADEX_KB_DIR, or
     GEMMADEX_WIKI_DB). A developer copy in software/knowledge_base/ is used as a
     seed if present.
  2. Local Kiwix `.zim` Wikipedia archives in GEMMADEX_KB_DIR (`wikipedia_en_*.zim`),
     read via the `zimdump` CLI (zim-tools) and cached into SQLite.
  3. Live Wikipedia REST summary API, only when GEMMADEX_ALLOW_NETWORK=1 and the
     caller passes allow_network=True. Results are cached for later offline use.

Wikipedia text is licensed CC BY-SA 4.0; the cache keeps each article URL for
attribution.
"""

from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

import config

WIKI_REST = "https://en.wikipedia.org/api/rest_v1/page/summary/"
USER_AGENT = "GemmaDex/0.1 (open-source offline field guide)"

REPO_KB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge_base")
KB_DIR = str(config.KB_DIR)


def _default_db_path() -> str:
    env_db = os.environ.get("GEMMADEX_WIKI_DB")
    if env_db:
        return env_db
    kb_db = os.path.join(KB_DIR, "wiki_cache.sqlite3")
    seed_db = os.path.join(REPO_KB_DIR, "wiki_cache.sqlite3")
    try:
        os.makedirs(KB_DIR, exist_ok=True)
    except OSError:
        return seed_db
    if not os.path.exists(kb_db) and os.path.exists(seed_db):
        try:
            shutil.copy2(seed_db, kb_db)
        except Exception:
            return seed_db
    return kb_db


def _discover_zim_files() -> List[str]:
    env_zim = os.environ.get("GEMMADEX_WIKI_ZIM")
    if env_zim and os.path.isfile(env_zim):
        return [env_zim]
    zims: List[str] = []
    for folder in (KB_DIR, REPO_KB_DIR):
        if os.path.isdir(folder):
            names = [n for n in os.listdir(folder) if n.endswith(".zim")]
            # Search small curated ZIMs (`top_mini`, `medicine_mini`) before the large `all_mini`.
            names.sort(
                key=lambda n: (
                    0 if "top" in n else (1 if "medicine" in n else (3 if "all" in n else 2)),
                    n,
                )
            )
            for name in names:
                zims.append(os.path.join(folder, name))
    return zims


DEFAULT_DB = _default_db_path()


class _ZimLeadExtractor(HTMLParser):
    """Lightweight stdlib HTML parser extracting title and lead paragraphs from Kiwix ZIM pages."""

    SKIP_TAGS = {"script", "style", "table", "sup", "figure", "figcaption", "nav", "footer"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self._in_p = False
        self.title_parts: List[str] = []
        self._cur_p: List[str] = []
        self.paragraphs: List[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = True
        elif t == "p":
            self._in_p = True
            self._cur_p = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t == "title":
            self._in_title = False
        elif t == "p" and self._in_p:
            self._in_p = False
            txt = " ".join("".join(self._cur_p).split()).strip()
            if len(txt) >= 40:
                self.paragraphs.append(txt)

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        elif self._in_p:
            self._cur_p.append(data)


class WikiKnowledgeEngine:
    """Cache-first + Offline-ZIM + REST-fallback Wikipedia lookup engine."""

    def __init__(self, db_path: Optional[str] = None, timeout: float = 4.0):
        self.db_path = db_path or _default_db_path()
        self.timeout = timeout
        self._lock = threading.Lock()
        self._online: Optional[bool] = None
        self._online_checked_at = 0.0
        self.zim_files: List[str] = _discover_zim_files()
        self.zimdump_bin: Optional[str] = shutil.which("zimdump") or (
            "/usr/bin/zimdump" if os.path.isfile("/usr/bin/zimdump") else None
        )
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS wiki_cache (
                    key         TEXT PRIMARY KEY,
                    title       TEXT,
                    extract     TEXT,
                    description TEXT,
                    url         TEXT,
                    fetched_at  REAL,
                    miss        INTEGER DEFAULT 0
                )
                """
            )
            c.commit()

    # ---------------- cache ----------------

    @staticmethod
    def _key(term: str) -> str:
        return " ".join(term.strip().lower().split())

    def _cache_get(self, term: str) -> Optional[Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as c:
            row = c.execute(
                "SELECT title, extract, description, url, miss FROM wiki_cache WHERE key = ?",
                (self._key(term),),
            ).fetchone()
        if not row:
            return None
        title, extract, description, url, miss = row
        if miss:
            return {"_miss": True}
        return {
            "title": title,
            "extract": extract,
            "description": description,
            "url": url,
            "cached": True,
        }

    def _cache_put(self, term: str, data: Optional[Dict[str, Any]]) -> None:
        with sqlite3.connect(self.db_path) as c:
            if data is None:
                c.execute(
                    "INSERT OR REPLACE INTO wiki_cache "
                    "(key,title,extract,description,url,fetched_at,miss) VALUES (?,?,?,?,?,?,1)",
                    (self._key(term), None, None, None, None, time.time()),
                )
            else:
                c.execute(
                    "INSERT OR REPLACE INTO wiki_cache "
                    "(key,title,extract,description,url,fetched_at,miss) VALUES (?,?,?,?,?,?,0)",
                    (
                        self._key(term),
                        data.get("title"),
                        data.get("extract"),
                        data.get("description"),
                        data.get("url"),
                        time.time(),
                    ),
                )
            c.commit()

    # ---------------- offline ZIM ----------------

    def _zim_read_html(self, zim_path: str, url_slug: str, depth: int = 0) -> Optional[str]:
        if not self.zimdump_bin or depth > 3:
            return None
        try:
            meta = subprocess.run(
                [self.zimdump_bin, "list", "--details", f"--url={url_slug}", zim_path],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if meta.returncode != 0:
                return None
            # Check ZIM-level redirect FIRST (`zimdump list --details` prints `* redirect index: <N>`,
            # whereas `zimdump show --url=...` fails on redirect entries!)
            for line in meta.stdout.splitlines():
                s = line.lstrip("* \t").strip()
                if s.lower().startswith("redirect index:"):
                    r_idx = s.split(":", 1)[1].strip()
                    r_show = subprocess.run(
                        [self.zimdump_bin, "show", f"--idx={r_idx}", zim_path],
                        capture_output=True,
                        text=True,
                        timeout=1.5,
                    )
                    if r_show.returncode == 0 and r_show.stdout.strip():
                        return r_show.stdout
            show = subprocess.run(
                [self.zimdump_bin, "show", f"--url={url_slug}", zim_path],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if show.returncode == 0 and show.stdout.strip():
                html_txt = show.stdout
                if 'http-equiv="refresh"' in html_txt.lower() and "url=" in html_txt.lower():
                    low = html_txt.lower()
                    u_idx = low.find("url=") + 4
                    end_q = len(html_txt)
                    for qch in ('"', "'", ">", ";"):
                        qi = html_txt.find(qch, u_idx)
                        if qi != -1 and qi < end_q:
                            end_q = qi
                    target = urllib.parse.unquote(html_txt[u_idx:end_q].strip().lstrip("./"))
                    if target and target != url_slug:
                        return self._zim_read_html(zim_path, target, depth + 1)
                return html_txt
        except Exception:
            return None
        return None

    def _fetch_zim(self, term: str) -> Optional[Dict[str, Any]]:
        if not self.zimdump_bin or not self.zim_files:
            return None
        clean = " ".join(term.strip().split())
        if not clean:
            return None
        slug_cap = (clean[0].upper() + clean[1:]).replace(" ", "_")
        slug_title = clean.title().replace(" ", "_")
        slug_lower = (clean[0].upper() + clean[1:].lower()).replace(" ", "_")
        candidates = []
        for s in (slug_cap, slug_lower, slug_title):
            if s not in candidates:
                candidates.append(s)

        for zim_path in self.zim_files:
            for slug in candidates:
                html_txt = self._zim_read_html(zim_path, slug)
                if not html_txt:
                    continue
                parser = _ZimLeadExtractor()
                try:
                    parser.feed(html_txt)
                except Exception:
                    continue
                if not parser.paragraphs:
                    continue
                raw_title = " ".join("".join(parser.title_parts).split()).strip()
                for suffix in (" - Wikipedia", " — Wikipedia"):
                    if raw_title.endswith(suffix):
                        raw_title = raw_title[: -len(suffix)].strip()
                title = raw_title or slug.replace("_", " ")
                extract = " ".join(parser.paragraphs[:2])[:1200].strip()
                return {
                    "title": title,
                    "extract": extract,
                    "description": f"Offline Wikipedia ZIM ({Path(zim_path).name})",
                    "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
                }
        return None

    # ---------------- network ----------------

    def is_online(self, recheck_after: float = 30.0) -> bool:
        """Cheap connectivity probe, memoized so we never stall the pipeline."""
        now = time.time()
        if self._online is not None and (now - self._online_checked_at) < recheck_after:
            return self._online
        try:
            req = urllib.request.Request(
                "https://en.wikipedia.org/api/rest_v1/",
                headers={"User-Agent": USER_AGENT},
                method="GET",
            )
            urllib.request.urlopen(req, timeout=2.0).read(64)
            self._online = True
        except Exception:
            self._online = False
        self._online_checked_at = now
        return self._online

    def _fetch(self, term: str) -> Optional[Dict[str, Any]]:
        url = WIKI_REST + urllib.parse.quote(term.replace(" ", "_"), safe="")
        d = None
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    d = json.loads(r.read().decode())
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return {"_not_found": True}
                if e.code in (429, 500, 502, 503, 504) and attempt == 0:
                    time.sleep(0.35)
                    continue
                return None
            except Exception:
                return None
        if d is None:
            return None
        if d.get("type", "").endswith("not_found"):
            return {"_not_found": True}
        extract = (d.get("extract") or "").strip()
        if not extract:
            return {"_not_found": True}
        return {
            "title": d.get("title"),
            "extract": extract,
            "description": d.get("description") or "",
            "url": (d.get("content_urls", {}).get("desktop", {}) or {}).get("page", ""),
        }

    # ---------------- public ----------------

    def lookup(self, term: str, allow_network: bool = True) -> Optional[Dict[str, Any]]:
        """Return a wiki record for `term` (SQLite -> Offline ZIM -> REST API), or None."""
        if not term or not term.strip():
            return None

        # Re-discover `.zim` files if a ZIM download just completed
        cur_zims = _discover_zim_files()
        if cur_zims != self.zim_files:
            self.zim_files = cur_zims

        cached = self._cache_get(term)
        if cached is not None:
            if not cached.get("_miss"):
                return cached
            # If previously marked miss before a new offline `.zim` arrived, retry offline ZIM!
            if self.zim_files:
                zim_retry = self._fetch_zim(term)
                if zim_retry is not None:
                    self._cache_put(term, zim_retry)
                    return zim_retry
            return None

        with self._lock:
            cached = self._cache_get(term)
            if cached is not None:
                return None if cached.get("_miss") else cached

            # 1. Offline Kiwix ZIM archive (works even when allow_network=False)
            zim_res = self._fetch_zim(term)
            if zim_res is not None:
                self._cache_put(term, zim_res)
                return zim_res

            # 2. Live Wikipedia REST API: opt-in (GEMMADEX_ALLOW_NETWORK=1) and only when online
            if not allow_network or not config.ALLOW_NETWORK or not self.is_online():
                return None

            res = self._fetch(term)
            if res is not None and res.get("_not_found"):
                self._cache_put(term, None)
                return None
            elif res is not None:
                self._cache_put(term, res)
                return res
            else:
                return None

    def format_wiki_context(
        self,
        scientific: str = "",
        common: str = "",
        max_chars: int = 600,
        allow_network: bool = True,
    ) -> str:
        """Build a compact prompt block. Prefers exact scientific binomial -> vernacular name -> Genus biology fallback."""
        rec = None
        genus = ""
        sci_parts = (scientific or "").strip().split()
        if len(sci_parts) >= 2 and len(sci_parts[0]) >= 3 and sci_parts[0][0].isalpha():
            genus = sci_parts[0]

        candidates: List[str] = []
        for term in (scientific, common, genus):
            clean = (term or "").strip()
            if clean and clean.lower() not in {c.lower() for c in candidates}:
                candidates.append(clean)

        matched_genus_fallback = False
        for term in candidates:
            rec = self.lookup(term, allow_network=allow_network)
            if rec:
                matched_genus_fallback = bool(genus and term.lower() == genus.lower() and term.lower() != (scientific or "").strip().lower())
                break
        if not rec:
            return ""
        extract = rec["extract"]
        if len(extract) > max_chars:
            cut = extract[:max_chars]
            dot = cut.rfind(". ")
            extract = (cut[: dot + 1] if dot > 120 else cut).strip()
        desc = f" ({rec['description']})" if rec.get("description") else ""
        hdr = f"WIKIPEDIA GENUS ({genus}): {rec['title']}{desc}" if matched_genus_fallback else f"WIKIPEDIA: {rec['title']}{desc}"
        return f"[{hdr}]\n{extract}"

    def search_cached_articles(self, query: str, limit: int = 3) -> list[Dict[str, Any]]:
        """Fast offline keyword search across cached Wikipedia titles, descriptions, and lead extracts."""
        q_raw = " ".join((query or "").strip().lower().split())
        if not q_raw:
            return []

        direct = self._cache_get(q_raw)
        if direct and not direct.get("_miss"):
            return [direct]

        # Try offline ZIM direct hit on query before scanning SQLite
        zim_direct = self._fetch_zim(q_raw)
        if zim_direct:
            self._cache_put(q_raw, zim_direct)
            return [zim_direct]

        stop = {
            "what", "whats", "when", "where", "which", "who", "whom", "whose", "why", "how",
            "with", "from", "that", "this", "these", "those", "have", "has", "had", "does", "did", "done",
            "is", "are", "was", "were", "be", "been", "being", "will", "would", "could", "should", "can", "may", "might",
            "about", "tell", "explain", "describe", "define", "difference", "between", "safe", "eat", "edible",
            "poisonous", "toxic", "you", "your", "the", "and", "for", "not", "but", "just", "general", "random",
            "many", "much", "far", "away", "long", "old", "big", "tall", "deep", "fast", "high", "wide", "heavy",
            "work", "works", "working", "make", "makes", "made", "making", "cause", "causes", "caused",
            "happen", "happens", "happened", "mean", "means", "meaning", "invented", "invent", "discovered", "discover",
            "take", "takes", "took", "give", "gives", "need", "needs", "used", "using", "uses", "call", "called",
            "grow", "grows", "growing", "tree", "trees", "plant", "plants", "bird", "birds", "animal", "animals",
            "species", "found", "central", "park", "look", "looks", "like", "into", "their", "there", "they", "them",
            "question", "fact", "facts", "know", "known", "most", "more", "some", "very", "really", "actually",
            "color", "colour", "change", "changes", "changing", "rise", "rises", "turn", "turns", "blue", "red", "green",
        }
        cleaned_chars = "".join(ch if (ch.isalnum() or ch.isspace() or ch == "-") else " " for ch in q_raw)
        raw_words = [t for t in cleaned_chars.split() if len(t) >= 3 and t not in stop]
        if not raw_words:
            return []

        # Build singularized variants so plural questions ("how do octopuses camouflage", "black holes") hit canonical ZIM titles
        tokens: list[str] = []
        for w in raw_words:
            if w not in tokens:
                tokens.append(w)
            sing = ""
            if len(w) >= 5 and w.endswith("ies"):
                sing = w[:-3] + "y"
            elif len(w) >= 5 and w.endswith("es") and (
                w.endswith(("uses", "ches", "shes", "xes", "zes", "oes"))
            ):
                sing = w[:-2]
            elif len(w) >= 4 and w.endswith("s") and not w.endswith(("ss", "us", "is", "os", "as")):
                sing = w[:-1]
            if sing and len(sing) >= 3 and sing not in stop and sing not in tokens:
                tokens.append(sing)

        # Candidate spans from raw_words first (excluding leading/trailing stop words), plus topic tokens
        words_all = [t for t in cleaned_chars.split() if len(t) >= 2]
        direct_hits: list[Dict[str, Any]] = []
        seen_titles: set[str] = set()
        candidate_phrases: list[str] = []
        for span in (3, 2):
            for i in range(0, len(words_all) - span + 1):
                chunk = words_all[i : i + span]
                if chunk[0] in stop or chunk[-1] in stop:
                    continue
                ph = " ".join(chunk)
                if len(ph) >= 4 and ph not in candidate_phrases:
                    candidate_phrases.append(ph)
                # Also singularized multi-word phrase (e.g. "black holes" -> "black hole")
                last_w = chunk[-1]
                if len(last_w) >= 4 and last_w.endswith("s") and not last_w.endswith(("ss", "us", "is")):
                    ph_sing = " ".join(chunk[:-1] + [last_w[:-1]])
                    if ph_sing not in candidate_phrases:
                        candidate_phrases.append(ph_sing)
        for tok in tokens:
            if len(tok) >= 3 and tok not in candidate_phrases:
                candidate_phrases.append(tok)

        for phrase in candidate_phrases:
            rec = self._cache_get(phrase)
            if not rec:
                zrec = self._fetch_zim(phrase)
                if zrec:
                    self._cache_put(phrase, zrec)
                    rec = zrec
            if rec and not rec.get("_miss") and rec.get("title") not in seen_titles:
                seen_titles.add(rec["title"])
                direct_hits.append(rec)
                if len(direct_hits) >= limit:
                    return direct_hits

        scored: list[tuple[int, Dict[str, Any]]] = []
        with sqlite3.connect(self.db_path) as c:
            rows = c.execute(
                "SELECT key, title, extract, description, url FROM wiki_cache WHERE miss = 0"
            ).fetchall()

        for key_s, title, extract, description, url in rows:
            if not title or title in seen_titles:
                continue
            tl = title.lower()
            kl = (key_s or "").lower()
            dl = (description or "").lower()
            el = (extract or "")[:360].lower()
            score = 0
            for tok in tokens:
                if tok == tl or tok == kl:
                    score += 20
                elif f" {tok} " in f" {tl} " or f" {tok} " in f" {kl} ":
                    score += 12
                elif len(tok) >= 6 and (tok in tl or tok in kl):
                    score += 7
                elif f" {tok} " in f" {dl} ":
                    score += 4
                elif f" {tok} " in f" {el} ":
                    score += 2
            if score >= 10:
                scored.append(
                    (
                        score,
                        {
                            "title": title,
                            "extract": extract or "",
                            "description": description or "",
                            "url": url or "",
                            "cached": True,
                        },
                    )
                )

        scored.sort(key=lambda item: item[0], reverse=True)
        out = list(direct_hits)
        for _, rec in scored:
            if rec["title"] not in seen_titles:
                seen_titles.add(rec["title"])
                out.append(rec)
                if len(out) >= limit:
                    break
        return out

    def stats(self) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as c:
            hits = c.execute("SELECT COUNT(*) FROM wiki_cache WHERE miss=0").fetchone()[0]
            misses = c.execute("SELECT COUNT(*) FROM wiki_cache WHERE miss=1").fetchone()[0]
        return {
            "cached_articles": hits,
            "cached_misses": misses,
            "db_path": self.db_path,
            "zim_archives": [os.path.basename(z) for z in self.zim_files],
        }


if __name__ == "__main__":
    import sys

    w = WikiKnowledgeEngine()
    print("stats:", w.stats())
    for t in sys.argv[1:] or [
        "Toxicodendron radicans",
        "Danaus plexippus",
        "Cardinalis cardinalis",
        "Amanita phalloides",
        "Homo sapiens",
    ]:
        print("\n---", t)
        print(w.format_wiki_context(scientific=t) or "  (no result)")
