"""Clean up OCR artifacts in extracted markdown.

pymupdf4llm extracts page text but leaves PDF/OCR artifacts: soft hyphens
left over from line-break hyphenation, ligature glyphs, slash-letter
misreads (`\\V` instead of `W`), broken words split by a soft-hyphen-induced
space, mid-word stray spaces in headings (`C HAP TER`), unknown joined-word
tokens (`oflanguage`), and substitutions like `n`-for-`u` or `nl`-for-`m`.

The cleaner runs four conservative tiers — each only applies a fix when the
change is unambiguous (deterministic patterns) or corroborated by a big
jump in word frequency (dictionary-confirmed joins, splits, and
substitutions). Code blocks are stashed before cleaning and restored after.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from wordfreq import zipf_frequency

from src.ingest.models import CleanedPageMarkdown, ExtractedDocument
from src.misc import timer

log = logging.getLogger(__name__)

_SOFT_HYPHEN = "­"
_REPLACEMENT_CHAR = "�"
_LIGATURES = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}

# Glyph misreads that are diagnostic on sight (the patterns don't appear
# in legitimate English prose). Applied unconditionally outside of code
# blocks. Extend as new misreads are spotted.
_SLASH_LETTER_PATTERNS: list[tuple[str, str]] = [
    (r"\\V", "W"),
    (r"\\v", "w"),
    (r"\\,V", "W"),
    (r"\\,v", "w"),
    (r'V"H', "WH"),
    (r'V"h', "Wh"),
    (r"!b(?=[a-z])", "th"),
]

# In-token OCR substitutions to try when a token is unknown. Each rule is
# (pattern_in_token, replacement_in_token); applied per-position so the
# candidate generator can try replacing any subset of occurrences.
_OCR_SUBSTITUTIONS: list[tuple[str, str]] = [
    ("rn", "m"),
    ("0", "o"),
    ("1", "l"),
    ("1", "m"),
    ("n", "u"),
    ("nl", "m"),
    ("ln", "m"),
    ("in", "m"),
    ("ll", "u"),
    ("fr", "ff"),
    ("l", "f"),
    ("l", "i"),
    ("i", "l"),
]

# Code blocks are stashed before cleaning; placeholders are restored after.
_CODE_RE = re.compile(r"```[\s\S]*?```|`[^`\n]*`")
_PLACEHOLDER_RE = re.compile(r"\x00(\d+)\x00")

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|\s+|[^\w\s]+")
_ALPHANUM_RE = re.compile(r"[A-Za-z0-9]+")
_HYPHEN_LINEBREAK_RE = re.compile(r"([A-Za-z]+)-\s*\n\s*([A-Za-z]+)")
# A run of ≥3 consecutive alpha tokens separated by single spaces.
_MULTI_RUN_RE = re.compile(r"[A-Za-z]+(?: [A-Za-z]+){2,}")

# Frequency thresholds (Zipf scale: 0..8).
_REAL_WORD_THRESHOLD = 3.0  # used by 2-frag join and tier 3d split
_MULTI_JOIN_THRESHOLD = 2.0  # used by ≥3-frag join (looser; technical words
#                             like "historicity" / "subordination" are zipf 2.4–2.6)
_SUB_CANDIDATE_THRESHOLD = 2.5  # used for tier 4 sub-candidate qualification
_UNKNOWN_THRESHOLD = 0.0  # used by 3d (split) — a joined unknown token
_TIER4_TRIGGER_ZIPF = 2.0  # tokens at or below this are eligible for in-token subs
_JOIN_FREQ_ADVANTAGE = 1.5  # joined / sub'd form must beat by this
_MIN_TOKEN_LEN_FOR_SUBS = 4
_MIN_TOKEN_LEN_FOR_SPLIT = 6
_MAX_SUB_POSITIONS = 4  # cap exponential candidate generation


@dataclass
class CleanResult:
    text: str
    counts: Counter


class MarkdownCleaner:
    @staticmethod
    @lru_cache(maxsize=None)
    def _zipf(word: str) -> float:
        """Cached `wordfreq.zipf_frequency` for English.

        The cleaner queries the same words thousands of times across a
        book — common words on every page, plus repeated unknown
        tokens. Caching turns ~95% of zipf calls into hash hits and is
        the dominant speedup for this stage. Cache size is bounded by
        unique tokens in the book (~10–50K for a typical long book).
        Callers must pass already-lowercased input so the cache key
        space stays small.
        """
        return zipf_frequency(word, "en")

    @timer
    def clean_document(self, extracted: ExtractedDocument) -> CleanedPageMarkdown:
        totals: Counter = Counter()
        cleaned: list[str] = []
        for page in extracted.pages:
            result = self.clean(page.markdown)
            cleaned.append(result.text)
            totals.update(result.counts)

            log.info(f"Finished cleaning, {len(cleaned)} done out of {len(extracted.pages)} total")

        if totals:
            log.info("markdown cleanup: %s", dict(totals))
        return CleanedPageMarkdown(pages=cleaned)

    def clean(self, text: str) -> CleanResult:
        counts: Counter = Counter()
        codes: list[str] = []

        def stash(m: re.Match) -> str:
            codes.append(m.group(0))
            return f"\x00{len(codes) - 1}\x00"

        cleaned = _CODE_RE.sub(stash, text)
        cleaned = self._tier1_unicode(cleaned, counts)
        cleaned = self._tier2_slash_letters(cleaned, counts)
        cleaned = self._tier3a_multi_runs(cleaned, counts)
        cleaned = self._tier3b_hyphen_joins(cleaned, counts)
        cleaned = self._tier3c_space_joins(cleaned, counts)
        # In-token fixes run before splits: a token like `tranma` has a
        # valid `tran`+`ma` split AND a valid `n`→`u` substitution to
        # `trauma`. Subs are usually the right answer for unknown alpha
        # tokens, so let them claim the token first.
        cleaned = self._tier4_subs(cleaned, counts)
        cleaned = self._tier3d_splits(cleaned, counts)

        def restore(m: re.Match) -> str:
            return codes[int(m.group(1))]

        cleaned = _PLACEHOLDER_RE.sub(restore, cleaned)
        return CleanResult(text=cleaned, counts=counts)

    @staticmethod
    def _tier1_unicode(text: str, counts: Counter) -> str:
        if _SOFT_HYPHEN in text:
            counts["soft_hyphens"] += text.count(_SOFT_HYPHEN)
            text = text.replace(_SOFT_HYPHEN, "")
        if _REPLACEMENT_CHAR in text:
            # Encoding failures: count for visibility, then strip so the
            # surrounding letters can flow together. Subsequent passes
            # (split / join) can repair what falls into a recognizable shape.
            counts["replacement_chars"] += text.count(_REPLACEMENT_CHAR)
            text = text.replace(_REPLACEMENT_CHAR, "")
        for glyph, repl in _LIGATURES.items():
            n = text.count(glyph)
            if n:
                counts["ligatures"] += n
                text = text.replace(glyph, repl)
        return text

    @staticmethod
    def _tier2_slash_letters(text: str, counts: Counter) -> str:
        for pattern, repl in _SLASH_LETTER_PATTERNS:
            text, n = re.subn(pattern, repl, text)
            counts["slash_letters"] += n
        return text

    @staticmethod
    def _tier3a_multi_runs(text: str, counts: Counter) -> str:
        """Stray spaces inside a token: `C HAP TER` → `CHAPTER`,
        `histo ri city` → `historicity`, `subor di nation` → `subordination`.

        For each run of ≥3 alpha tokens separated by single spaces, find the
        longest contiguous span whose lowercased join is a real word AND
        whose joined frequency clears the rarest fragment by the join
        advantage (same threshold as 2-frag joins). Subsumes the previous
        caps-only rule. 2-frag runs are handled by the chain join below.
        """

        def repl(m: re.Match) -> str:
            words = m.group(0).split(" ")
            for length in range(len(words), 2, -1):  # ≥3
                for start in range(0, len(words) - length + 1):
                    span = words[start : start + length]
                    joined = "".join(span)
                    if MarkdownCleaner._zipf(joined.lower()) >= _MULTI_JOIN_THRESHOLD:
                        counts["multi_joins"] += 1
                        return " ".join(
                            words[:start] + [joined] + words[start + length :]
                        )
            return m.group(0)

        return _MULTI_RUN_RE.sub(repl, text)

    @staticmethod
    def _tier3b_hyphen_joins(text: str, counts: Counter) -> str:
        def repl(m: re.Match) -> str:
            a, b = m.group(1), m.group(2)
            if MarkdownCleaner._should_join(a, b):
                counts["hyphen_joins"] += 1
                return a + b
            return m.group(0)

        return _HYPHEN_LINEBREAK_RE.sub(repl, text)

    @staticmethod
    def _tier3c_space_joins(text: str, counts: Counter) -> str:
        # Walk word/sep/word triples; allow chain-joining (a+b joined,
        # then try (a+b)+c).
        tokens = _TOKEN_RE.findall(text)
        i = 0
        while i + 2 < len(tokens):
            a, sep, b = tokens[i], tokens[i + 1], tokens[i + 2]
            if (
                a.isalpha()
                and b.isalpha()
                and sep
                and sep.strip() == ""
                and "\n\n" not in sep
                and MarkdownCleaner._should_join(a, b)
            ):
                tokens[i] = a + b
                del tokens[i + 1 : i + 3]
                counts["space_joins"] += 1
                continue
            i += 1
        return "".join(tokens)

    @staticmethod
    def _tier3d_splits(text: str, counts: Counter) -> str:
        """Split unknown joined tokens like `oflanguage` → `of language`.

        For each unknown alphabetic token of length ≥6, try every internal
        split. Among splits where both fragments are real frequent words,
        pick the one with the highest min-fragment-zipf — and apply only
        if that score beats the next-best by at least the join advantage.
        """

        def fix(m: re.Match) -> str:
            tok = m.group(0)
            # Cheapest predicates first: O(1) length check before O(n) isalpha.
            if len(tok) < _MIN_TOKEN_LEN_FOR_SPLIT or not tok.isalpha():
                return tok
            if MarkdownCleaner._zipf(tok.lower()) > _UNKNOWN_THRESHOLD:
                return tok
            candidates: list[tuple[float, str, str]] = []
            for i in range(2, len(tok) - 1):
                a, b = tok[:i], tok[i:]
                az = MarkdownCleaner._zipf(a.lower())
                bz = MarkdownCleaner._zipf(b.lower())
                if az >= _REAL_WORD_THRESHOLD and bz >= _REAL_WORD_THRESHOLD:
                    candidates.append((min(az, bz), a, b))
            if not candidates:
                return tok
            candidates.sort(reverse=True)
            top = candidates[0]
            if (
                len(candidates) > 1
                and top[0] - candidates[1][0] < _JOIN_FREQ_ADVANTAGE
            ):
                return tok
            counts["splits"] += 1
            return f"{top[1]} {top[2]}"

        return _ALPHANUM_RE.sub(fix, text)

    @staticmethod
    def _tier4_subs(text: str, counts: Counter) -> str:
        def fix(m: re.Match) -> str:
            tok = m.group(0)
            if len(tok) < _MIN_TOKEN_LEN_FOR_SUBS or not any(c.isalpha() for c in tok):
                return tok
            lower = tok.lower()
            tok_zipf = MarkdownCleaner._zipf(lower)
            if tok_zipf > _TIER4_TRIGGER_ZIPF:
                return tok
            candidates = MarkdownCleaner._sub_candidates(lower)
            if len(candidates) != 1:
                return tok
            fixed = candidates.pop()
            # Require a frequency advantage so we don't swap a rare-but-real
            # word for a slightly-less-rare one.
            if MarkdownCleaner._zipf(fixed) - tok_zipf < _JOIN_FREQ_ADVANTAGE:
                return tok
            counts["subs"] += 1
            if tok[0].isupper():
                fixed = fixed[0].upper() + fixed[1:]
            return fixed

        return _ALPHANUM_RE.sub(fix, text)

    @staticmethod
    def _should_join(a: str, b: str) -> bool:
        joined_zipf = MarkdownCleaner._zipf((a + b).lower())
        if joined_zipf < _REAL_WORD_THRESHOLD:
            return False
        rarer = min(
            MarkdownCleaner._zipf(a.lower()),
            MarkdownCleaner._zipf(b.lower()),
        )
        return joined_zipf - rarer >= _JOIN_FREQ_ADVANTAGE

    @staticmethod
    def _sub_candidates(tok: str) -> set[str]:
        """All real-word candidates obtained by applying any non-empty
        subset of position-specific substitutions to `tok`.

        Bails out as soon as two distinct candidates are found — the
        caller (`_tier4_subs`) only applies a fix when there's exactly
        one candidate, so additional candidates can't change the
        outcome and we can skip the rest of the search space.
        """
        out: set[str] = set()
        for src, dst in _OCR_SUBSTITUTIONS:
            positions: list[int] = []
            i = 0
            while True:
                i = tok.find(src, i)
                if i == -1:
                    break
                positions.append(i)
                i += len(src)
            if not positions or len(positions) > _MAX_SUB_POSITIONS:
                continue
            for mask in range(1, 1 << len(positions)):
                cursor = 0
                parts: list[str] = []
                for bit in range(len(positions)):
                    if mask & (1 << bit):
                        pos = positions[bit]
                        parts.append(tok[cursor:pos])
                        parts.append(dst)
                        cursor = pos + len(src)
                parts.append(tok[cursor:])
                cand = "".join(parts)
                if MarkdownCleaner._zipf(cand) >= _SUB_CANDIDATE_THRESHOLD:
                    out.add(cand)
                    if len(out) >= 2:
                        return out
        return out
