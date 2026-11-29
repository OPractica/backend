import re
import unicodedata

from app.services.preferences.dictionary import (
    AMBIGUOUS_PATTERNS,
    AMBIGUOUS_PREFERENCES,
    PREFERENCE_DICTIONARY,
    PREFERENCE_PATTERNS,
)
from app.services.preferences.negation import detect_negative_preferences

SUPPORTED_LANGUAGES = {"ru", "ro", "en"}

# Speech recognition and keyboards spell the same word in different ways:
# Romanian with comma or cedilla diacritics or without them, Russian with or
# without "ё", apostrophes and hyphens as different characters.
# All of them are reduced to one plain form before matching.
CHARACTER_FOLDING = str.maketrans(
    {
        "ă": "a",
        "â": "a",
        "î": "i",
        "ș": "s",
        "ş": "s",
        "ț": "t",
        "ţ": "t",
        "ё": "е",
        "’": "'",
        "‘": "'",
        "ʼ": "'",
        "‐": "-",
        "‑": "-",
    }
)


def normalize(text: str) -> str:
    """Normalize text for multilingual preference matching."""
    text = unicodedata.normalize("NFC", text)
    text = text.casefold().translate(CHARACTER_FOLDING)
    return " ".join(text.split())


# Words of negations and requests that are not in the preference phrases but
# decide their meaning ("nu vreau", "не нужен", "don't need").
_MARKER_WORDS = {
    "ru": "нужно нужен нужна нужны хочу надо требуется должно",
    "ro": "vreau nevoie trebuie doresc liniste",
    "en": "need want needed required",
}
# Words that look like a keyword after one wrong letter but mean something else
_NOT_TYPOS = {
    "ru": {"тихон", "окнах"},
    "ro": {"fereastra"},
    "en": {"quite", "white", "windy", "docker", "monitoring"},
}


def _vocabulary(language: str) -> frozenset[str]:
    words: set[str] = {w for w in _MARKER_WORDS[language].split() if len(w) >= 5}
    for source in (PREFERENCE_DICTIONARY, AMBIGUOUS_PREFERENCES):
        for translations in source.values():
            for phrase in translations.get(language, []):
                words.update(re.findall(r"\w+", normalize(phrase)))
    return frozenset(word for word in words if len(word) >= 5)


VOCABULARY = {language: _vocabulary(language) for language in SUPPORTED_LANGUAGES}
_MARKERS = {
    language: frozenset(words.split()) for language, words in _MARKER_WORDS.items()
}


def _one_edit_apart(a: str, b: str) -> bool:
    """True if b is a with one letter replaced, added, removed, or two swapped."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        if len(diff) == 1:
            return True
        # "monitros" -> "monitors": two neighbouring letters swapped
        return (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and a[diff[0]] == b[diff[1]]
            and a[diff[1]] == b[diff[0]]
        )
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    for i in range(len(long_)):
        if long_[:i] + long_[i + 1 :] == short:
            return True
    return False


def correct_misheard(normalized_text: str, language: str) -> str:
    """Fix words that speech recognition got one letter wrong.

    "linistt" -> "linistit", "ferastra" -> "fereastra", "монитров" -> "мониторов"
    are fixed only towards words of the preference vocabulary, so ordinary
    words are not touched. Short words stay as they are: one letter changes
    their meaning too easily. Only negation words ("vreu" -> "vreau") are
    fixed from 4 letters, because a lost negation turns a wish around.
    """
    vocabulary = VOCABULARY[language]
    markers = _MARKERS[language]
    not_typos = _NOT_TYPOS[language]

    def fix(match: re.Match[str]) -> str:
        word = match.group(0)
        if len(word) < 4 or word in vocabulary or word in not_typos:
            return word
        candidates = markers if len(word) < 5 else vocabulary
        for known in sorted(candidates, key=lambda k: (abs(len(k) - len(word)), k)):
            if len(known) < 6 and len(word) >= 5 and known not in markers:
                continue
            if known[0] == word[0] and _one_edit_apart(word, known):
                return known
        return word

    return re.sub(r"\w+", fix, normalized_text)


def contains_phrase(normalized_text: str, phrase: str) -> bool:
    """Check whether a complete preference phrase occurs in the text."""
    normalized_phrase = normalize(phrase)
    pattern = rf"(?<!\w){re.escape(normalized_phrase)}(?!\w)"
    return re.search(pattern, normalized_text) is not None


def mentions(normalized_text: str, phrases: list[str], patterns: list[str]) -> bool:
    """Check the text for a ready phrase or a word-form pattern."""
    return any(contains_phrase(normalized_text, phrase) for phrase in phrases) or any(
        re.search(pattern, normalized_text) for pattern in patterns
    )


def extract_preferences(text: str, language: str = "ru") -> dict:
    """Extract positive, negative, and ambiguous seat preferences."""
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported language")

    normalized_text = correct_misheard(normalize(text), language)

    attributes: dict[str, bool | int] = {}
    needs_clarification: list[str] = []

    # Step 1: Extract positive preferences.
    for preference, translations in PREFERENCE_DICTIONARY.items():
        phrases = translations.get(language, [])
        patterns = PREFERENCE_PATTERNS[preference].get(language, [])

        if not mentions(normalized_text, phrases, patterns):
            continue

        if preference == "two_monitors":
            attributes["monitors_min"] = 2
        else:
            attributes[preference] = True

    # Step 2: Detect explicitly rejected and optional preferences.
    negative_preferences = detect_negative_preferences(
        normalized_text,
        language,
    )

    # Step 3: Apply negative preferences over positive matches.
    for preference, value in negative_preferences.items():
        if preference == "two_monitors":
            if value is False or value is None:
                attributes.pop("monitors_min", None)
            continue

        if value is None:
            attributes.pop(preference, None)
        else:
            attributes[preference] = value

    # Step 4: Find preferences requiring clarification.
    for preference, translations in AMBIGUOUS_PREFERENCES.items():
        phrases = translations.get(language, [])
        patterns = AMBIGUOUS_PATTERNS[preference].get(language, [])

        if mentions(normalized_text, phrases, patterns):
            needs_clarification.append(preference)

    return {
        "language": language,
        "attributes": attributes,
        "needs_clarification": needs_clarification,
    }
