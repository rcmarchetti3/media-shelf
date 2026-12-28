"""Find titles in a collection from roughly what someone remembers.

A title matches when it contains the typed text, or every typed word in any
order. Only when nothing does are close titles offered, so a search that is
right never brings back near misses.
"""

import re
import unicodedata
from collections.abc import Hashable, Iterable
from difflib import SequenceMatcher

# What people type for a longer name, already normalized
SHORT_FORMS = {
    "ny": "new york",
    "nyc": "new york city",
    "la": "los angeles",
    "dc": "washington",
    "vs": "versus",
    "pt": "part",
    "vol": "volume",
}

# Too common to say anything about which title is meant
FILLER = {"a", "an", "and", "at", "for", "from", "in", "of", "on", "or", "the", "to", "with"}

WORD_SIMILARITY = 0.75  # "lost" for "last"
MIN_SCORE = 0.7  # share of the typed letters whose word is in the title
NEAR_BEST = 0.1  # drop titles scoring clearly below the best one


def normalize(text: str) -> str:
    """Lower case, without accents or punctuation, words separated by one space."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    plain = re.sub(r"['’]", "", plain).replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", plain))


def _has_word(word: str, title: str) -> bool:
    """The title has a word starting with this one, or what it is short for."""
    padded = f" {title}"
    return f" {word}" in padded or (
        word in SHORT_FORMS and f" {SHORT_FORMS[word]} " in f"{padded} "
    )


def _similar_word(word: str, title: str) -> bool:
    if _has_word(word, title):
        return True
    if len(word) < 4:  # one letter off is another word at this length
        return False
    return any(
        SequenceMatcher(None, word, other).ratio() >= WORD_SIMILARITY for other in title.split()
    )


def matching_ids[K: Hashable](query: str, titles: Iterable[tuple[K, str]]) -> list[K]:
    """The ids whose title fits the query, in the order given."""
    raw = query.strip().casefold()
    words = normalize(query).split()
    rows = [(key, title.casefold(), normalize(title)) for key, title in titles]

    found = [
        key
        for key, lowered, title in rows
        if raw in lowered or (words and all(_has_word(w, title) for w in words))
    ]
    if found:
        return found

    telling = [w for w in words if w not in FILLER]
    if not telling:
        return []
    total = sum(map(len, telling))
    scores = {
        key: sum(len(w) for w in telling if _similar_word(w, title)) / total
        for key, _, title in rows
    }
    cutoff = max(MIN_SCORE, max(scores.values(), default=0) - NEAR_BEST)
    return [key for key, score in scores.items() if score >= cutoff]
