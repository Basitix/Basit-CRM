# Arabic Text Utilities

## Purpose
Provides lightweight Arabic script normalization (Eastern Arabic digits, diacritics/tashkeel, tatweel, Alef/Teh Marbuta/Yaa/Hamza unification) plus Egyptian real-estate keyword extraction and synonym matching.

## Where it lives
- `app/arabic_utils.py` (109 lines — `normalize_arabic()`, `extract_keywords()`, `expand_synonyms()`, `contains_egyptian_real_estate_terms()`, `matches_arabic_text()`, `SYNONYMS`, `KEYWORD_TO_ROOT`)
- Tests: partially exercised in `tests/test_search_engine_feasibility.py:test_scenario_8_arabic_text_search_and_dialect`

## How it works
- `normalize_arabic(text)` translates Eastern Arabic digits (`٠-٩`) and separators, strips tashkeel/tatweel, unifies Alef/Teh Marbuta/Yaa/Hamza variants, collapses whitespace, and lowercases.
- `extract_keywords(text)` normalizes, tokenizes `\w+`, and filters short tokens + hard-coded Egyptian real-estate stopwords.
- `expand_synonyms(token)` / `matches_arabic_text()` look up tokens in `KEYWORD_TO_ROOT` / `SYNONYMS` (18 real-estate dialect roots) for substring matching.

## External dependencies
- **Libraries**: Pure Python stdlib (`re`, `typing`).
- **Env vars / Secrets / DB / External APIs**: None.

## Data & DB
- None.

## Coupling
- **Imports from app**: **Zero**.
- **App imports from it**: `ai.py`, `ai_parser.py`, `search_engine.py`, `search_feasibility.py`, `outbound_queue.py`. *(Notably, `app/corechat/`, `app/link_analysis.py`, `app/phone_scanner.py`, and frontend `ownerCrypto.js`/`ui.js` do NOT use it and duplicate normalization inline!)*
- **CRM-specific logic mixed in**: `SYNONYMS`, `KEYWORD_TO_ROOT`, `contains_egyptian_real_estate_terms()`, and real-estate stopwords (`عايز`, `دور`, `حدود`, etc.) are mixed directly into the generic normalizer file.
- **Global state**: Module-level compiled regexes and constant dicts.

## Configuration today
- **100% Hard-coded**: Regex rules, stopwords, and real-estate synonym dictionaries.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 4/5** — Zero app imports and 109 pure-Python lines; just needs real-estate `SYNONYMS`/stopwords split out from generic `normalize_arabic()`.
- **Editability: 5/5** — Tiny, pure functional module with immediate clarity.
- **Configurability: 2/5** — Stopwords and synonym packs are hard-coded instead of injectable dictionaries.
- **Test coverage / verifiability: 2/5** — Only partially exercised inside one benchmark test (`expand_synonyms` and `matches_arabic_text` have no dedicated unit tests, which hid the broken `KEYWORD_TO_ROOT` lookup bug; static audit did not run `pytest`).
- **Overall Core-readiness: 3.25/5**

## Extraction plan
1. Lift generic normalization (`normalize_arabic`, `normalize_digits`, `tokenize_arabic`) into `packages/py-core/basitix_core/text/arabic.py` (plus a matching `packages/ui/text/arabic.js` so frontend `ownerCrypto.js` and `ui.js` stop duplicating it).
2. Replace all 5+ duplicate backend normalizers (`corechat/geo.py`, `corechat/interpreter.py`, `corechat/copilot.py`, `link_analysis.py`, `phone_scanner.py`, `ai.py`) with imports from `basitix_core.text.arabic`.
3. Keep the real-estate `SYNONYMS` and stopwords in the CRM app as a `SynonymDictionary` passed to Core's generic matcher, and fix the `KEYWORD_TO_ROOT` normalization bug.
4. Proposed public interface:
   ```python
   def normalize_arabic(text: str, *, unify_teh_marbuta: bool = True, unify_yaa: bool = True,
                        normalize_digits: bool = True, lower: bool = True) -> str: ...
   def extract_keywords(text: str, *, stopwords: AbstractSet[str] = frozenset(), min_len: int = 2) -> list[str]: ...

   class SynonymMatcher:
       def __init__(self, roots_to_variants: Mapping[str, Sequence[str]]): ...
       def expand(self, token: str) -> set[str]: ...
       def matches(self, pattern_words: Iterable[str], target_text: str) -> bool: ...
   ```
5. **Extension points**: Per-app `SynonymMatcher` dictionaries (POS product terms, Teacher curriculum terms, CRM real-estate terms) and custom stopword sets.

## Risks & blockers
- **Broken reverse lookup bug (`arabic_utils.py:42-45, 81`)**: `KEYWORD_TO_ROOT` keys on *unnormalized* strings (e.g., `"هادئة"`, `"إطلالة"`), whereas `expand_synonyms()` looks up `normalize_arabic(token)` (`"هادئه"`, `"اطلاله"`), causing silent misses on any variant with `ة/أ/إ/آ/ى/ئ/ؤ`.
- **Stopword collision**: `extract_keywords()` strips `"دور"` ("search/floor") as a stopword even though `"دور"` is a root in `SYNONYMS`.
- **Substring false positives**: `contains_egyptian_real_estate_terms()` uses raw substring matching on short roots (`"بيع"`, `"دور"`).

## Effort
**S** — Zero dependencies; extract immediately as a foundational Core utility and unify all 6 duplicated normalizers across the codebase.
