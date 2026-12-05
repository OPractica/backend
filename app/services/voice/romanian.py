"""Put back Romanian office words that speech recognition bends.

Azure Speech and Whisper write a Romanian booking request with mistakes that
repeat: the live check gave "o cupinte rog un loc ... ă cu dou monitoare, un
loc la jam" for "ocupă-mi te rog un loc ... cu două monitoare, un loc la geam".
The preference parser and the assistant look for the right words ("la geam",
"două monitoare"), so the text is corrected before it reaches them.

Each fix is for one known mistake and is narrow on purpose: a word that is
also a right Romanian word ("gem" is jam, "rezervăm" is "we book") is changed
only next to the words that show the mistake. Kinds of mistakes:
- sounds written the wrong way: "jam" or "djam" for "geam", "dou" for "două";
- words split or joined: "o cupă-mi", "rezervăm ei", "terog";
- diacritics left out where the word without them does not exist: "langa",
  "doua", "maine", "liniste";
- hesitations and repeated words: "ă", "ăă", "îî", "un un loc".
"""

import re
from collections.abc import Callable

FLAGS = re.IGNORECASE | re.UNICODE

# Words that are not Romanian without their diacritics: they are put back,
# so "langa fereastra" is found like "lângă fereastră"
DIACRITICS = {
    "langa": "lângă",
    "doua": "două",
    "maine": "mâine",
    "poimaine": "poimâine",
    "fara": "fără",
    "liniste": "liniște",
    "linistit": "liniștit",
    "linistita": "liniștită",
    "statie": "stație",
    "galagie": "gălăgie",
    "fereastă": "fereastră",
    "ferestră": "fereastră",
    "fereasta": "fereastră",
    "monitore": "monitoare",
    "terog": "te rog",
    "te-rog": "te rog",
    "unloc": "un loc",
    "poi mâine": "poimâine",
    "poi maine": "poimâine",
    "poimâini": "poimâine",
    "an docare": "andocare",
    "andocar": "andocare",
}


def _keep_case(found: str, replacement: str) -> str:
    """The replacement starts with a capital letter if the found text did."""
    if found[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _replace(pattern: str, replacement: str) -> Callable[[str], str]:
    compiled = re.compile(pattern, FLAGS)
    return lambda text: compiled.sub(
        lambda m: _keep_case(m.group(0), m.expand(replacement)), text
    )


FIXES: list[Callable[[str], str]] = [
    # Colloquial Moldovan "bronează-mi" is not in the recognizers' vocabulary:
    # they write "Brănează-mi", "Brânează-mi", "Brunează-mi"
    _replace(r"\bbr[ăâaîiu]n(?:ea|e|a)z([ăa])", r"broneaz\1"),
    # "Brână-mi" (live check): the middle "-ea-" is lost
    _replace(
        r"\bbr[ăâaîou]n[ăa](?=\s*-\s*mi\b|\s+mi\s+(?:te\s+rog|un|o|locul|sala)\b)",
        "bronează",
    ),
    _replace(r"\b(bronează)\s+mi\b(?!-)", r"\1-mi"),
    # Whisper writes it "Progneaza-mi"; "prognozează" (forecasts) has an "o" and stays
    _replace(r"\bprogn(?:ea|e)z([ăa])(?=\s*-?\s*mi\b)", r"broneaz\1"),
    # "o cupinte rog", "o cupă-mi te rog", "o cupa mi", "ocupami" for "ocupă-mi"
    _replace(r"\bo\s+cupinte(?=\s+rog\b)", "ocupă-mi te"),
    _replace(r"\bo\s+cup(?:[ăa]\s*-?\s*mi|ă|a|i)(?=\s+(?:te\s+)?rog\b)", "ocupă-mi"),
    _replace(r"\bo\s*cup[ăa]\s*-?\s*mi\b", "ocupă-mi"),
    # "Salută cu pun te rog" for "Salut, ocupă-mi te rog": the "o" of "ocupă"
    # is joined to "Salut" and "cupă-mi" is heard as "cu pun"
    _replace(r"\b(salut)[ăa]\s+cu\s*pun[ăa]?(?=\s+(?:te\s+)?rog\b)", r"\1, ocupă-mi"),
    _replace(
        r"\b(?:o\s+)?cu\s*pun[ăa]?(?:\s*-?\s*mi)?(?=\s+(?:te\s+)?rog\b)", "ocupă-mi"
    ),
    # "rezervăm ei", "rezervăm i", "rezerva mi", "rezervami" for "rezervă-mi";
    # "rezervăm" alone is a right word ("let us book") and stays
    _replace(r"\b(rezerv|ocup)[ăa]m\s+(?:ei|i|îi)\b", r"\1ă-mi"),
    # "Ocupăm, te rog" (Whisper): "we occupy, please" is not said to the assistant
    _replace(r"\b(rezerv|ocup)[ăa]m\s*,?(?=\s+te\s+rog\b)", r"\1ă-mi"),
    # "mi-a", "mi-ai" ("rezerva mi-a plăcut") are right words and stay
    _replace(r"\b(rezerv|ocup)[ăa]\s*-?\s*mi\b(?!-)", r"\1ă-mi"),
    _replace(r"\b(rezerv|ocup)ami\b", r"\1ă-mi"),
    # "bronează, îmi te rog" for "bronează-mi te rog": "-mi" heard as "îmi";
    # "Rezervă, îmi trebuie un loc" is right and stays
    _replace(
        r"\b(rezerv|ocup|broneaz)[ăa]\s*,?\s+îmi"
        r"(?=\s+(?:te\s+rog|un|o|locul|sala)\b)",
        r"\1ă-mi",
    ),
    _replace(r"\bbroneaz[ăa]\s*-?\s*(mi|ne)\b(?!-)", r"bronează-\1"),
    # "geam" (window): "jam", "djam", "jeam", "gean", "gheam" are not Romanian
    # words; "gem" (jam) and "ghem" (ball of yarn) are, so they are changed only
    # after "la", "lângă" or "spre", where a window is meant
    _replace(r"\b(?:jam|djam|jeam|dgeam|gean|gheam)\b", "geam"),
    _replace(r"\b(la|lângă|langa|lîngă|spre)\s+(?:gem|ghem)\b", r"\1 geam"),
    # "două" before what is counted: "dou", "doă", "dooă", and "doi" (wrong gender)
    _replace(
        r"\b(?:dou|doă|dooă|douâ|doi)(?=\s+(?:monitoare|ecrane|display-uri|ore)\b)",
        "două",
    ),
    # "de la 9-a până la 10": "nouă" (nine o'clock) written as the ordinal
    # "9-a" (the ninth); an hour after "de la", "până la" or "ora" is a time
    _replace(r"\b(de\s+la|până\s+la|pana\s+la|ora|orele)\s+(\d{1,2})-a\b", r"\1 \2"),
]

WORD_FIXES = re.compile(
    r"\b(?:"
    + "|".join(re.escape(w) for w in sorted(DIACRITICS, key=len, reverse=True))
    + r")\b",
    FLAGS,
)

# A hesitation is not a word in Romanian: "ă", "ăă", "îî", "âm", "ăăm", "hm", "mmm", "eee"
HESITATION = re.compile(
    r"(?:(?<=\s)|^)(?:[ăâî]{1,4}m?|h?m{2,}|hm|e{3,})(?:[,.](?=\s)|\.\.\.)?(?:\s+|$)",
    FLAGS,
)
# "un un loc", "la la geam": a stutter; "da da" and numbers are said twice on purpose
REPEATED = re.compile(r"\b([^\W\d_]{2,})(\s+\1\b)+", FLAGS)
KEEP_REPEATED = {"da", "nu", "foarte"}


def _remove_repeats(text: str) -> str:
    def fix(match: re.Match[str]) -> str:
        word = match.group(1)
        return match.group(0) if word.casefold() in KEEP_REPEATED else word

    return REPEATED.sub(fix, text)


def fix_romanian(text: str) -> str:
    """Romanian text as it was said, with office words written right."""
    text = HESITATION.sub("", text)
    text = _remove_repeats(text)
    text = WORD_FIXES.sub(
        lambda m: _keep_case(m.group(0), DIACRITICS[m.group(0).casefold()]), text
    )
    for fix in FIXES:
        text = fix(text)
    return re.sub(r" {2,}", " ", text).strip()
