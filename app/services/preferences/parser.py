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

    normalized_text = normalize(text)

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
